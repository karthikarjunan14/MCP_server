"""Automated unit and integration tests for MCP Streamable HTTP Transport."""

import asyncio
import os
import unittest
from unittest.mock import patch
import uvicorn

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from src.config.server import ServerConfig
from src.server import mcp, parse_server_config


class TestServerConfig(unittest.TestCase):
    """Validate ServerConfig defaults, environment parsing, and CLI flag overrides."""

    def test_default_server_config(self) -> None:
        cfg = ServerConfig()
        self.assertEqual(cfg.transport, "stdio")
        self.assertEqual(cfg.host, "0.0.0.0")
        self.assertEqual(cfg.port, 8000)
        self.assertEqual(cfg.streamable_http_path, "/mcp")
        self.assertEqual(cfg.name, "company-mcp-server")
        self.assertEqual(cfg.version, "0.1.0")

    def test_server_config_from_env_stdio(self) -> None:
        env = {"TRANSPORT": "stdio", "PORT": "8000", "HOST": "0.0.0.0"}
        with patch.dict(os.environ, env, clear=True):
            cfg = ServerConfig.from_env()
            self.assertEqual(cfg.transport, "stdio")
            self.assertEqual(cfg.host, "0.0.0.0")
            self.assertEqual(cfg.port, 8000)

    def test_server_config_from_env_http(self) -> None:
        env = {
            "TRANSPORT": "streamable-http",
            "HOST": "127.0.0.1",
            "PORT": "8080",
            "MCP_PATH": "/mcp",
        }
        with patch.dict(os.environ, env, clear=True):
            cfg = ServerConfig.from_env()
            self.assertEqual(cfg.transport, "streamable-http")
            self.assertEqual(cfg.host, "127.0.0.1")
            self.assertEqual(cfg.port, 8080)
            self.assertEqual(cfg.streamable_http_path, "/mcp")

    def test_server_config_env_variants(self) -> None:
        for variant in ("http", "streamable_http", "streamable-http", "STREAMABLE_HTTP"):
            with patch.dict(os.environ, {"MCP_TRANSPORT": variant}, clear=True):
                cfg = ServerConfig.from_env()
                self.assertEqual(cfg.transport, "streamable-http")

    def test_parse_server_config_cli_override(self) -> None:
        with patch("sys.argv", ["server.py", "--transport", "streamable-http", "--port", "9000", "--host", "127.0.0.1", "--path", "/custom_mcp"]):
            cfg = parse_server_config()
            self.assertEqual(cfg.transport, "streamable-http")
            self.assertEqual(cfg.host, "127.0.0.1")
            self.assertEqual(cfg.port, 9000)
            self.assertEqual(cfg.streamable_http_path, "/custom_mcp")


class TestStreamableHTTPProtocol(unittest.TestCase):
    """End-to-end MCP protocol tests over Streamable HTTP transport."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.port = 8289
        cls.endpoint = f"http://127.0.0.1:{cls.port}/mcp"
        cls.app = mcp.streamable_http_app(streamable_http_path="/mcp", host="127.0.0.1")
        cls.config = uvicorn.Config(
            cls.app,
            host="127.0.0.1",
            port=cls.port,
            log_level="warning",
        )
        cls.server = uvicorn.Server(cls.config)

        cls.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(cls.loop)
        cls.server_task = cls.loop.create_task(cls.server.serve())
        cls.loop.run_until_complete(asyncio.sleep(0.5))

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.should_exit = True
        cls.loop.run_until_complete(cls.server_task)
        cls.loop.close()

    def _run(self, coro):
        return self.loop.run_until_complete(coro)

    def test_01_initialize_and_capabilities(self) -> None:
        """Verify MCP initialize handshake returns server info and protocol capabilities."""
        async def _test():
            async with streamable_http_client(self.endpoint) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    init_res = await session.initialize()
                    self.assertEqual(init_res.server_info.name, "company-mcp-server")
                    self.assertEqual(init_res.server_info.version, "0.1.0")
                    self.assertIsNotNone(init_res.capabilities)

        self._run(_test())

    def test_02_list_tools(self) -> None:
        """Verify all 8 PostgreSQL tools are exposed over Streamable HTTP."""
        async def _test():
            async with streamable_http_client(self.endpoint) as (read_stream, write_stream):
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

        self._run(_test())

    def test_03_list_resources(self) -> None:
        """Verify resources and resource templates are reachable over Streamable HTTP."""
        async def _test():
            async with streamable_http_client(self.endpoint) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    res = await session.list_resources()
                    self.assertGreaterEqual(len(res.resources), 1)
                    self.assertTrue(any(r.name == "postgres_schemas_overview" for r in res.resources))

        self._run(_test())

    def test_04_list_prompts(self) -> None:
        """Verify all 6 PostgreSQL prompts are registered and listable over Streamable HTTP."""
        async def _test():
            async with streamable_http_client(self.endpoint) as (read_stream, write_stream):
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

        self._run(_test())

    def test_05_tool_invocation_list_schemas_all_databases(self) -> None:
        """Verify live tool execution against all 5 databases over Streamable HTTP."""
        async def _test():
            databases = ["fms", "vms2", "sakthidb", "root_tracking", "pagila"]
            async with streamable_http_client(self.endpoint) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    for db in databases:
                        result = await session.call_tool("list_schemas", {"database": db})
                        self.assertIsNotNone(result.content)
                        text_content = result.content[0].text
                        self.assertIn('"success": true', text_content)
                        self.assertIn(f'"database": "{db}"', text_content)

        self._run(_test())

    def test_06_safe_readonly_query_execution(self) -> None:
        """Verify safe read-only SQL query execution over Streamable HTTP."""
        async def _test():
            async with streamable_http_client(self.endpoint) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    result = await session.call_tool(
                        "execute_readonly_query",
                        {"database": "sakthidb", "query": "SELECT 1 AS health_check, 'ok' AS status;"},
                    )
                    self.assertIsNotNone(result.content)
                    text_content = result.content[0].text
                    self.assertIn('"success": true', text_content)
                    self.assertIn("health_check", text_content)

        self._run(_test())

    def test_07_destructive_queries_rejected_over_http(self) -> None:
        """Verify security controls reject destructive SQL mutations over Streamable HTTP."""
        async def _test():
            destructive_queries = [
                "DROP TABLE users;",
                "INSERT INTO users (id, name) VALUES (1, 'attacker');",
                "DELETE FROM orders WHERE id = 1;",
                "UPDATE accounts SET balance = 1000000;",
                "ALTER TABLE users ADD COLUMN hacked boolean;",
                "TRUNCATE TABLE logs;",
                "GRANT ALL PRIVILEGES ON ALL TABLES TO public;",
                "REVOKE SELECT ON ALL TABLES FROM mcp_user_p;",
            ]
            async with streamable_http_client(self.endpoint) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    for d_query in destructive_queries:
                        result = await session.call_tool(
                            "execute_readonly_query",
                            {"database": "sakthidb", "query": d_query},
                        )
                        self.assertIsNotNone(result.content)
                        text_content = result.content[0].text
                        self.assertIn('"success": false', text_content)
                        self.assertTrue("SecurityValidationError" in text_content or "ValidationError" in text_content)

        self._run(_test())

    def test_08_invalid_database_and_identifiers_rejected(self) -> None:
        """Verify security controls reject unapproved database aliases and malicious SQL injection identifiers."""
        async def _test():
            async with streamable_http_client(self.endpoint) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    # Invalid database alias
                    res_db = await session.call_tool("list_schemas", {"database": "unapproved_db_injection"})
                    self.assertIn('"success": false', res_db.content[0].text)
                    self.assertTrue("AuthorizationDenied" in res_db.content[0].text or "DatabaseValidationError" in res_db.content[0].text)

                    # Invalid schema injection
                    res_schema = await session.call_tool("list_tables", {"database": "sakthidb", "schema": "public; DROP TABLE users;"})
                    self.assertIn('"success": false', res_schema.content[0].text)
                    self.assertIn("ValidationError", res_schema.content[0].text)

        self._run(_test())



if __name__ == "__main__":
    unittest.main()
