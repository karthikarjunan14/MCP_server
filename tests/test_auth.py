"""Automated unit tests verifying the Step 18 Authentication Boundary and Trust Model."""

import unittest
import asyncio
from unittest.mock import patch

from mcp.server.mcpserver import MCPServer
from src.tools.postgres import register_postgres_tools
from src.config.database import APPROVED_DATABASE_ALIASES, DatabaseValidationError


class TestAuthenticationBoundary(unittest.TestCase):
    """Validate process boundary security, credential isolation, and anti-bypass controls."""

    def setUp(self) -> None:
        self.server = MCPServer(name="auth-test-server", version="0.1.0")
        register_postgres_tools(self.server)

    def test_01_tool_signatures_do_not_accept_credentials(self) -> None:
        """Verify that no tool accepts username, password, host, or DSN parameters."""
        tools = {t.name: t for t in asyncio.run(self.server.list_tools())}
        forbidden_params = {"password", "username", "user", "host", "port", "dsn", "connection_string"}

        for tool_name, tool in tools.items():
            props = set(tool.input_schema.get("properties", {}).keys())
            overlap = props.intersection(forbidden_params)
            self.assertEqual(
                overlap,
                set(),
                f"Tool '{tool_name}' must not expose authentication parameters to clients. Found: {overlap}",
            )

    def test_02_no_authentication_tools_exposed(self) -> None:
        """Verify that fake authentication tools (e.g., login, authenticate) are not exposed."""
        tools = [t.name for t in asyncio.run(self.server.list_tools())]
        forbidden_tool_names = {"login", "auth", "authenticate", "authenticate_user", "set_credentials"}
        for f_name in forbidden_tool_names:
            self.assertNotIn(f_name, tools)

    def test_03_client_cannot_inject_arbitrary_database_target(self) -> None:
        """Verify that clients cannot supply external database hosts or unauthorized databases."""
        malicious_targets = [
            "evil_host.com/db",
            "postgres://attacker:pass@remote:8012/db",
            "106.51.152.194:8012/admin",
            "root_tracking; SET ROLE postgres;",
        ]
        for target in malicious_targets:
            res = asyncio.run(self.server.call_tool("list_schemas", {"database": target}))
            self.assertFalse(res.is_error)
            text = res.content[0].text
            self.assertTrue(
                "AuthorizationDenied" in text or "DatabaseValidationError" in text,
                f"Expected authorization/validation denial, got: {text}",
            )
            self.assertNotIn("password", text.lower())

    def test_04_all_approved_aliases_resolve_internally(self) -> None:
        """Verify that only the 5 approved database aliases can be addressed."""
        self.assertEqual(
            set(APPROVED_DATABASE_ALIASES.keys()),
            {"fms", "vms2", "sakthidb", "root_tracking", "pagila"},
        )


if __name__ == "__main__":
    unittest.main()
