"""Automated security test suite covering all Step 17 security controls and threat vectors."""

import unittest
import asyncio
from unittest.mock import patch

from mcp.server.mcpserver import MCPServer
from src.tools.postgres import register_postgres_tools
from src.config.database import (
    APPROVED_DATABASE_ALIASES,
    DatabaseConfig,
    DatabaseValidationError,
    normalize_database_alias,
)
from src.services.postgres import (
    DatabaseNotConnectedError,
    IdentifierValidationError,
    QueryValidationError,
    validate_identifier,
    validate_limit,
    validate_readonly_query,
    MAX_QUERY_LENGTH,
    MAX_ROW_LIMIT,
)


class TestSecurityControls(unittest.TestCase):
    """Comprehensive unit tests covering all 22 security audit requirements."""

    def setUp(self) -> None:
        self.server = MCPServer(name="security-test-server", version="0.1.0")
        register_postgres_tools(self.server)

    # 1. Valid database alias
    def test_01_valid_database_alias(self) -> None:
        for alias in ["fms", "vms2", "sakthidb", "root_tracking", "pagila"]:
            normalized = normalize_database_alias(alias)
            self.assertIn(normalized, APPROVED_DATABASE_ALIASES)

    # 2. Invalid database alias
    def test_02_invalid_database_alias_rejected(self) -> None:
        invalid_aliases = [
            "unauthorized_db",
            "production_admin",
            "postgres_master",
            "../../etc/passwd",
            "sakthidb; DROP TABLE users;",
            "' OR '1'='1",
        ]
        for alias in invalid_aliases:
            with self.assertRaises(DatabaseValidationError):
                normalize_database_alias(alias)

    # 3. Valid schema
    def test_03_valid_schema(self) -> None:
        valid_schemas = ["public", "vms", "asset_inventory", "service_provider", "operations"]
        for s in valid_schemas:
            self.assertEqual(validate_identifier(s, "schema"), s)

    # 4. Malicious schema identifier injection
    def test_04_malicious_schema_injection_rejected(self) -> None:
        malicious_schemas = [
            "public; DROP TABLE users;",
            "public' OR '1'='1",
            "schema--comment",
            "public/*comment*/",
            "schema\nname",
            "../../schema",
        ]
        for s in malicious_schemas:
            with self.assertRaises(IdentifierValidationError):
                validate_identifier(s, "schema")

    # 5. Valid table identifier
    def test_05_valid_table(self) -> None:
        valid_tables = ["users", "test_data", "route_tracking_sessions", "provider_availability"]
        for t in valid_tables:
            self.assertEqual(validate_identifier(t, "table_name"), t)

    # 6. Malicious table identifier
    def test_06_malicious_table_injection_rejected(self) -> None:
        malicious_tables = [
            "users; DELETE FROM accounts;",
            "users' UNION SELECT * FROM passwords--",
            "table name with space",
            "table$evil;",
            "a" * 64,  # Exceeds max 63 chars
        ]
        for t in malicious_tables:
            with self.assertRaises(IdentifierValidationError):
                validate_identifier(t, "table_name")

    # 7. Valid SELECT query
    def test_07_valid_select_queries(self) -> None:
        valid_queries = [
            "SELECT 1;",
            "SELECT current_database(), current_user;",
            "SELECT id, name FROM users WHERE active = true;",
            "WITH active_users AS (SELECT * FROM users) SELECT count(*) FROM active_users;",
            "EXPLAIN SELECT * FROM test_data;",
            "SHOW search_path;",
        ]
        for q in valid_queries:
            self.assertTrue(len(validate_readonly_query(q)) > 0)

    # 8. INSERT rejection
    def test_08_insert_rejection(self) -> None:
        with self.assertRaises(QueryValidationError):
            validate_readonly_query("INSERT INTO users (name) VALUES ('hacker');")

    # 9. UPDATE rejection
    def test_09_update_rejection(self) -> None:
        with self.assertRaises(QueryValidationError):
            validate_readonly_query("UPDATE users SET is_admin = true;")

    # 10. DELETE rejection
    def test_10_delete_rejection(self) -> None:
        with self.assertRaises(QueryValidationError):
            validate_readonly_query("DELETE FROM audit_logs WHERE id = 1;")

    # 11. DROP rejection
    def test_11_drop_rejection(self) -> None:
        with self.assertRaises(QueryValidationError):
            validate_readonly_query("DROP TABLE users CASCADE;")

    # 12. ALTER rejection
    def test_12_alter_rejection(self) -> None:
        with self.assertRaises(QueryValidationError):
            validate_readonly_query("ALTER TABLE users DROP COLUMN password;")

    # 13. TRUNCATE rejection
    def test_13_truncate_rejection(self) -> None:
        with self.assertRaises(QueryValidationError):
            validate_readonly_query("TRUNCATE TABLE session_logs;")

    # 14. CREATE rejection
    def test_14_create_rejection(self) -> None:
        with self.assertRaises(QueryValidationError):
            validate_readonly_query("CREATE TABLE backdoors (cmd text);")

    # 15. GRANT rejection
    def test_15_grant_rejection(self) -> None:
        with self.assertRaises(QueryValidationError):
            validate_readonly_query("GRANT ALL PRIVILEGES ON ALL TABLES TO public;")

    # 16. REVOKE rejection
    def test_16_revoke_rejection(self) -> None:
        with self.assertRaises(QueryValidationError):
            validate_readonly_query("REVOKE SELECT ON users FROM analyst;")

    # 17. Multiple-statement injection rejection
    def test_17_multiple_statement_rejection(self) -> None:
        multi_statements = [
            "SELECT 1; DELETE FROM users;",
            "SELECT * FROM users; DROP TABLE logs;",
            "SELECT 1; UPDATE users SET active = false;",
            "SELECT 1; INSERT INTO users (name) VALUES ('x');",
        ]
        for q in multi_statements:
            with self.assertRaises(QueryValidationError):
                validate_readonly_query(q)

    # 18. Oversized query rejection
    def test_18_oversized_query_rejection(self) -> None:
        huge_query = "SELECT " + ("a" * (MAX_QUERY_LENGTH + 100))
        with self.assertRaises(QueryValidationError) as ctx:
            validate_readonly_query(huge_query)
        self.assertIn("maximum allowed length", str(ctx.exception))

    # 19. Excessive result limit clamping
    def test_19_excessive_result_limit_clamping(self) -> None:
        self.assertEqual(validate_limit(999999), MAX_ROW_LIMIT)
        self.assertEqual(validate_limit(-100), 50)
        self.assertEqual(validate_limit(0), 50)
        self.assertEqual(validate_limit(25), 25)

    # 20. Secret masking
    def test_20_secret_masking(self) -> None:
        cfg = DatabaseConfig(
            alias="fms",
            host="10.0.0.1",
            port=8012,
            dbname="fms_db",
            user="mcp_user",
            password="very_secret_password_12345",
        )
        safe_dsn = cfg.get_safe_conninfo()
        self.assertNotIn("very_secret_password_12345", safe_dsn)
        self.assertIn("password='***'", safe_dsn)

        repr_str = repr(cfg)
        self.assertNotIn("very_secret_password_12345", repr_str)
        self.assertIn("password='***'", repr_str)

    # 21. Safe error response envelope
    def test_21_safe_error_responses(self) -> None:
        # Unknown database returns sanitized envelope without exposing secrets
        res = asyncio.run(self.server.call_tool("list_schemas", {"database": "invalid_alias"}))
        self.assertFalse(res.is_error)
        text = res.content[0].text
        self.assertTrue(
            "AuthorizationDenied" in text or "DatabaseValidationError" in text,
            f"Expected authorization/validation denial, got: {text}",
        )
        self.assertNotIn("password", text.lower())

    # 22. Five-database isolation
    def test_22_five_database_isolation(self) -> None:
        approved = set(APPROVED_DATABASE_ALIASES.keys())
        expected = {"fms", "vms2", "sakthidb", "root_tracking", "pagila"}
        self.assertEqual(approved, expected)


if __name__ == "__main__":
    unittest.main()
