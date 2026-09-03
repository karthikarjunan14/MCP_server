"""Automated tests for Claude Desktop MCP Client Integration."""

import asyncio
import os
import sys
import unittest
from unittest.mock import patch
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


class TestClaudeDesktopIntegration(unittest.TestCase):
    """Verify that Claude Desktop bridge successfully connects to Streamable HTTP server in Docker."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.python_exe = sys.executable
        cls.bridge_script = os.path.abspath(
            os.path.join(os.path.dirname(__file__), "..", "src", "client_bridge.py")
        )
        cls.endpoint = "http://localhost:8000/mcp"

    def test_01_claude_bridge_initialize_and_capabilities(self) -> None:
        """Verify MCP initialize handshake via client bridge."""
        async def _test():
            params = StdioServerParameters(
                command=self.python_exe,
                args=[self.bridge_script, self.endpoint],
            )
            async with stdio_client(params) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    init_res = await session.initialize()
                    self.assertEqual(init_res.server_info.name, "company-mcp-server")
                    self.assertEqual(init_res.server_info.version, "0.1.0")
                    self.assertIsNotNone(init_res.capabilities)

        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(_test())
        finally:
            loop.close()

    def test_02_claude_bridge_tool_discovery(self) -> None:
        """Verify all 8 read-only tools are exposed to Claude Desktop."""
        async def _test():
            params = StdioServerParameters(
                command=self.python_exe,
                args=[self.bridge_script, self.endpoint],
            )
            async with stdio_client(params) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    tools_res = await session.list_tools()
                    tool_names = {t.name for t in tools_res.tools}
                    expected_tools = {
                        "list_schemas",
                        "list_tables",
                        "describe_table",
                        "get_table_data",
                        "get_table_stats",
                        "execute_readonly_query",
                        "list_views",
                        "describe_view",
                    }
                    self.assertTrue(expected_tools.issubset(tool_names))
                    self.assertEqual(len(tools_res.tools), 8)

        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(_test())
        finally:
            loop.close()

    def test_03_claude_bridge_resource_discovery(self) -> None:
        """Verify resources are discoverable by Claude Desktop."""
        async def _test():
            params = StdioServerParameters(
                command=self.python_exe,
                args=[self.bridge_script, self.endpoint],
            )
            async with stdio_client(params) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    res = await session.list_resources()
                    self.assertGreaterEqual(len(res.resources), 1)
                    self.assertTrue(any(r.name == "postgres_schemas_overview" for r in res.resources))

        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(_test())
        finally:
            loop.close()

    def test_04_claude_bridge_prompt_discovery(self) -> None:
        """Verify all 6 workflow prompts are discoverable by Claude Desktop."""
        async def _test():
            params = StdioServerParameters(
                command=self.python_exe,
                args=[self.bridge_script, self.endpoint],
            )
            async with stdio_client(params) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    prompts_res = await session.list_prompts()
                    prompt_names = {p.name for p in prompts_res.prompts}
                    expected_prompts = {
                        "database_overview",
                        "analyze_table",
                        "analyze_view",
                        "generate_readonly_query",
                        "analyze_query_results",
                        "find_related_tables",
                    }
                    self.assertTrue(expected_prompts.issubset(prompt_names))
                    self.assertEqual(len(prompts_res.prompts), 6)

        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(_test())
        finally:
            loop.close()

    def test_05_claude_bridge_all_five_databases(self) -> None:
        """Verify multi-database queries execute over Claude bridge to Docker container."""
        async def _test():
            databases = ["fms", "vms2", "sakthidb", "root_tracking", "pagila"]
            params = StdioServerParameters(
                command=self.python_exe,
                args=[self.bridge_script, self.endpoint],
            )
            async with stdio_client(params) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    for db in databases:
                        result = await session.call_tool("list_schemas", {"database": db})
                        self.assertIsNotNone(result.content)
                        text_content = result.content[0].text
                        self.assertIn('"success": true', text_content)
                        self.assertIn(f'"database": "{db}"', text_content)

        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(_test())
        finally:
            loop.close()

    def test_06_claude_bridge_destructive_rejection(self) -> None:
        """Verify destructive mutations are blocked through Claude bridge."""
        async def _test():
            destructive_queries = [
                "DROP TABLE users;",
                "DELETE FROM accounts;",
                "UPDATE customers SET balance = 0;",
                "INSERT INTO logs VALUES ('attack');",
            ]
            params = StdioServerParameters(
                command=self.python_exe,
                args=[self.bridge_script, self.endpoint],
            )
            async with stdio_client(params) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    for bad_sql in destructive_queries:
                        result = await session.call_tool(
                            "execute_readonly_query",
                            {"database": "sakthidb", "query": bad_sql},
                        )
                        self.assertIsNotNone(result.content)
                        text_content = result.content[0].text
                        self.assertIn('"success": false', text_content)
                        self.assertTrue("SecurityValidationError" in text_content or "ValidationError" in text_content)

        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(_test())
        finally:
            loop.close()


if __name__ == "__main__":
    unittest.main()
