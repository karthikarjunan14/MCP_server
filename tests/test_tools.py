"""Automated tests for PostgreSQL MCP tools, validation rules, and registration using standard unittest."""

import unittest
import asyncio
from unittest.mock import patch
from mcp.server.mcpserver import MCPServer
from src.tools.postgres import register_postgres_tools
from src.services.postgres import (
    DatabaseNotConnectedError,
    validate_identifier,
    validate_limit,
    validate_readonly_query,
    IdentifierValidationError,
    QueryValidationError,
)

EXPECTED_TOOLS = [
    "list_schemas",
    "list_tables",
    "describe_table",
    "get_table_data",
    "get_table_stats",
    "execute_readonly_query",
    "list_views",
    "describe_view",
]


class TestToolRegistration(unittest.TestCase):
    """Validate tool registration and tool surface."""

    def setUp(self) -> None:
        self.server = MCPServer(name="test-server", version="0.1.0")
        register_postgres_tools(self.server)

    def test_registered_tool_count_and_names(self) -> None:
        tools = asyncio.run(self.server.list_tools())
        tool_names = [t.name for t in tools]

        self.assertEqual(len(tools), 8, f"Expected exactly 8 tools, got {len(tools)}: {tool_names}")
        self.assertCountEqual(tool_names, EXPECTED_TOOLS)

    def test_tool_descriptions_present(self) -> None:
        tools = asyncio.run(self.server.list_tools())
        for tool in tools:
            self.assertTrue(tool.description and len(tool.description.strip()) > 0)

    def test_tool_parameter_schemas(self) -> None:
        tools = {t.name: t for t in asyncio.run(self.server.list_tools())}

        # get_table_data parameters
        gtd_props = tools["get_table_data"].input_schema.get("properties", {})
        self.assertIn("database", gtd_props)
        self.assertIn("table_name", gtd_props)
        self.assertIn("schema", gtd_props)
        self.assertIn("limit", gtd_props)
        self.assertIn("offset", gtd_props)

        # execute_readonly_query parameters
        eroq_props = tools["execute_readonly_query"].input_schema.get("properties", {})
        self.assertIn("database", eroq_props)
        self.assertIn("query", eroq_props)
        self.assertIn("limit", eroq_props)


class TestIdentifierValidation(unittest.TestCase):
    """Validate PostgreSQL identifier sanitization and security checks."""

    def test_valid_identifiers(self) -> None:
        valid_names = [
            "public",
            "users",
            "order_items_2026",
            "_internal_state",
            "audit$log",
            "UsersTable",
        ]
        for name in valid_names:
            self.assertEqual(validate_identifier(name), name)

    def test_invalid_identifiers_rejected(self) -> None:
        invalid_names = [
            "",
            "   ",
            "users; DROP TABLE accounts;",
            "users--comment",
            "123invalid_start",
            "schema.table",
            "table with spaces",
            "table'name",
            'table"name',
            "a" * 64,  # Exceeds max 63 characters
        ]
        for name in invalid_names:
            with self.assertRaises(IdentifierValidationError):
                validate_identifier(name)


class TestLimitValidation(unittest.TestCase):
    """Validate limit clamping and bounds."""

    def test_limit_defaults_and_clamping(self) -> None:
        self.assertEqual(validate_limit(50), 50)
        self.assertEqual(validate_limit(-10, default=50), 50)
        self.assertEqual(validate_limit(0, default=50), 50)
        self.assertEqual(validate_limit(5000, max_limit=1000), 1000)
        self.assertEqual(validate_limit(100, max_limit=1000), 100)


class TestReadOnlyQueryValidation(unittest.TestCase):
    """Validate strict read-only query policy enforcement."""

    def test_valid_readonly_queries(self) -> None:
        valid_queries = [
            "SELECT id, name FROM users",
            "SELECT count(*) FROM orders WHERE created_at > '2026-01-01'",
            "WITH active AS (SELECT * FROM users WHERE active = true) SELECT * FROM active",
            "EXPLAIN SELECT * FROM customer_data",
            "SHOW timezone",
            "SELECT * FROM items;",
        ]
        for query in valid_queries:
            cleaned = validate_readonly_query(query)
            self.assertTrue(len(cleaned) > 0)

    def test_destructive_queries_rejected(self) -> None:
        destructive_queries = [
            "INSERT INTO users (name) VALUES ('alice')",
            "UPDATE users SET active = false",
            "DELETE FROM users WHERE id = 1",
            "MERGE INTO target USING source ON target.id = source.id WHEN MATCHED THEN UPDATE SET value = source.value",
            "DROP TABLE users",
            "DROP DATABASE testdb",
            "ALTER TABLE users ADD COLUMN age INT",
            "TRUNCATE TABLE logs",
            "CREATE TABLE temp_table (id INT)",
            "CREATE USER hacker WITH PASSWORD '123'",
            "GRANT ALL PRIVILEGES ON ALL TABLES TO public",
            "REVOKE SELECT ON users FROM analyst",
            "VACUUM FULL users",
            "ANALYZE users",
            "BEGIN; SELECT 1; COMMIT;",
            "SELECT 1; DROP TABLE users;",
            "/* bypass comment */ DROP TABLE users",
            "-- line comment\nDELETE FROM orders",
            "COPY users TO '/tmp/out.csv'",
            "EXECUTE some_prepared_stmt",
        ]
        for query in destructive_queries:
            with self.assertRaises(QueryValidationError, msg=f"Should reject: {query}"):
                validate_readonly_query(query)

    def test_empty_query_rejected(self) -> None:
        with self.assertRaises(QueryValidationError):
            validate_readonly_query("")
        with self.assertRaises(QueryValidationError):
            validate_readonly_query("   ")


class TestToolExecutionEnvelope(unittest.TestCase):
    """Validate tool execution structured responses and error envelopes."""

    def setUp(self) -> None:
        self.server = MCPServer(name="test-server", version="0.1.0")
        register_postgres_tools(self.server)

    def test_unconnected_database_returns_clean_error(self) -> None:
        with patch("src.services.postgres.PostgresService._get_pool", side_effect=DatabaseNotConnectedError("Offline")):
            result = asyncio.run(self.server.call_tool("list_schemas", {"database": "sakthidb"}))
            self.assertFalse(result.is_error)
            content = result.content[0].text
            self.assertIn("DatabaseNotConnected", content)
            self.assertIn("success", content)

    def test_invalid_database_returns_validation_error(self) -> None:
        result = asyncio.run(self.server.call_tool("list_schemas", {"database": "invalid_hacker_db"}))
        self.assertFalse(result.is_error)
        content = result.content[0].text
        self.assertTrue(
            "AuthorizationDenied" in content or "DatabaseValidationError" in content,
            f"Expected rejection, got: {content}",
        )

    def test_invalid_identifier_returns_validation_error(self) -> None:
        result = asyncio.run(self.server.call_tool("list_tables", {"database": "sakthidb", "schema": "invalid; schema"}))
        self.assertFalse(result.is_error)
        content = result.content[0].text
        self.assertIn("ValidationError", content)

    def test_destructive_query_tool_call_rejected(self) -> None:
        result = asyncio.run(self.server.call_tool("execute_readonly_query", {"database": "sakthidb", "query": "DROP TABLE users"}))
        self.assertFalse(result.is_error)
        content = result.content[0].text
        self.assertIn("SecurityValidationError", content)
        self.assertIn("forbidden", content.lower())


if __name__ == "__main__":
    unittest.main()
