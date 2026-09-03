"""Automated tests for PostgreSQL MCP prompts using standard unittest."""

import unittest
import asyncio
from mcp.server.mcpserver import MCPServer
from src.tools.postgres import register_postgres_tools
from src.resources.postgres import register_postgres_resources
from src.prompts.postgres import register_postgres_prompts

EXPECTED_PROMPTS = [
    "database_overview",
    "analyze_table",
    "analyze_view",
    "analyze_query_results",
    "find_related_tables",
    "generate_readonly_query",
]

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

EXPECTED_STATIC_RESOURCES = [
    "postgres://schemas",
]

EXPECTED_RESOURCE_TEMPLATES = [
    "postgres://schema/{schema_name}",
    "postgres://table/{schema_name}/{table_name}",
    "postgres://view/{schema_name}/{view_name}",
]


class TestPromptRegistration(unittest.TestCase):
    """Validate prompt registration and metadata."""

    def setUp(self) -> None:
        self.server = MCPServer(name="test-server", version="0.1.0")
        register_postgres_tools(self.server)
        register_postgres_resources(self.server)
        register_postgres_prompts(self.server)

    def test_registered_prompt_count_and_names(self) -> None:
        prompts = asyncio.run(self.server.list_prompts())
        prompt_names = [p.name for p in prompts]

        self.assertEqual(len(prompts), 6, f"Expected exactly 6 prompts, got {len(prompts)}: {prompt_names}")
        self.assertCountEqual(prompt_names, EXPECTED_PROMPTS)

    def test_prompt_descriptions_present(self) -> None:
        prompts = asyncio.run(self.server.list_prompts())
        for prompt in prompts:
            self.assertTrue(prompt.description and len(prompt.description.strip()) > 0)

    def test_existing_tools_remain_unchanged(self) -> None:
        tools = asyncio.run(self.server.list_tools())
        tool_names = [t.name for t in tools]
        self.assertEqual(len(tools), 8)
        self.assertCountEqual(tool_names, EXPECTED_TOOLS)

    def test_existing_resources_remain_unchanged(self) -> None:
        resources = asyncio.run(self.server.list_resources())
        templates = asyncio.run(self.server.list_resource_templates())
        self.assertEqual(len(resources), 1)
        self.assertEqual([r.uri for r in resources], EXPECTED_STATIC_RESOURCES)
        self.assertEqual(len(templates), 3)
        self.assertCountEqual([t.uri_template for t in templates], EXPECTED_RESOURCE_TEMPLATES)


class TestPromptGeneration(unittest.TestCase):
    """Validate prompt message generation, parameter interpolation, and safety rules."""

    def setUp(self) -> None:
        self.server = MCPServer(name="test-server", version="0.1.0")
        register_postgres_tools(self.server)
        register_postgres_resources(self.server)
        register_postgres_prompts(self.server)

    def test_database_overview_prompt(self) -> None:
        res = asyncio.run(self.server.get_prompt("database_overview", {"schema": "analytics"}))
        content = res.messages[0].content.text
        self.assertIn("analytics", content)
        self.assertIn("list_schemas", content)
        self.assertIn("read-only", content.lower())

    def test_analyze_table_prompt(self) -> None:
        res = asyncio.run(self.server.get_prompt("analyze_table", {"table_name": "users", "schema": "auth"}))
        content = res.messages[0].content.text
        self.assertIn("auth.users", content)
        self.assertIn("describe_table", content)
        self.assertIn("get_table_stats", content)
        self.assertIn("read-only", content.lower())

    def test_analyze_view_prompt(self) -> None:
        res = asyncio.run(self.server.get_prompt("analyze_view", {"view_name": "monthly_sales", "schema": "public"}))
        content = res.messages[0].content.text
        self.assertIn("public.monthly_sales", content)
        self.assertIn("describe_view", content)
        self.assertIn("read-only", content.lower())

    def test_analyze_query_results_prompt(self) -> None:
        res = asyncio.run(
            self.server.get_prompt(
                "analyze_query_results",
                {"query": "SELECT count(*) FROM orders", "result_summary": "15000 records"},
            )
        )
        content = res.messages[0].content.text
        self.assertIn("SELECT count(*) FROM orders", content)
        self.assertIn("15000 records", content)
        self.assertIn("execute_readonly_query", content)

    def test_find_related_tables_prompt(self) -> None:
        res = asyncio.run(self.server.get_prompt("find_related_tables", {"table_name": "orders", "schema": "store"}))
        content = res.messages[0].content.text
        self.assertIn("store.orders", content)
        self.assertIn("foreign key", content.lower())
        self.assertIn("describe_table", content)

    def test_generate_readonly_query_prompt(self) -> None:
        res = asyncio.run(
            self.server.get_prompt(
                "generate_readonly_query",
                {"user_request": "Calculate total sales by region", "table_name": "sales", "schema": "finance"},
            )
        )
        content = res.messages[0].content.text
        self.assertIn("Calculate total sales by region", content)
        self.assertIn("finance.sales", content)
        self.assertIn("Prohibited", content)
        self.assertIn("INSERT", content)
        self.assertIn("DROP", content)
        self.assertIn("execute_readonly_query", content)


if __name__ == "__main__":
    unittest.main()
