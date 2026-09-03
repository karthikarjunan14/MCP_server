"""Automated unit tests for Step 19 Authorization Model and Policy Enforcement."""

import unittest
import asyncio
from unittest.mock import patch

from mcp.server.mcpserver import MCPServer
from src.tools.postgres import register_postgres_tools
from src.services.authz import (
    AuthorizationDeniedError,
    AuthorizationEngine,
    Permission,
    Role,
    authz_engine,
    TOOL_PERMISSION_MAP,
    ROLE_PERMISSIONS,
)
from src.services.postgres import QueryValidationError, validate_readonly_query


class TestAuthorizationModel(unittest.TestCase):
    """Validate RBAC, default-deny policy, tool permissions, and anti-bypass controls."""

    def setUp(self) -> None:
        self.server = MCPServer(name="authz-test-server", version="0.1.0")
        register_postgres_tools(self.server)
        self.engine = AuthorizationEngine()

    # 1 - 8: Verify all 8 tools require Permission.READ and are authorized for Role.READ_ONLY
    def test_01_all_8_tools_require_read_permission(self) -> None:
        expected_tools = [
            "list_schemas",
            "list_tables",
            "describe_table",
            "get_table_data",
            "get_table_stats",
            "execute_readonly_query",
            "list_views",
            "describe_view",
        ]
        for t in expected_tools:
            self.assertEqual(
                TOOL_PERMISSION_MAP.get(t),
                Permission.READ,
                f"Tool '{t}' must map to Permission.READ",
            )
            self.assertTrue(
                self.engine.is_tool_authorized(t, Role.READ_ONLY),
                f"Tool '{t}' must be authorized for Role.READ_ONLY",
            )

    # 9: Denial for unknown database
    def test_09_unknown_database_denied(self) -> None:
        with self.assertRaises(AuthorizationDeniedError):
            self.engine.authorize_tool_call("list_schemas", "unauthorized_enterprise_db")

    # 10: Denial for arbitrary database connection string / DSN
    def test_10_arbitrary_dsn_denied(self) -> None:
        with self.assertRaises(AuthorizationDeniedError):
            self.engine.authorize_tool_call("list_tables", "postgresql://attacker@remote:8012/evil")

    # 11: Denial for write SQL
    def test_11_write_sql_denied(self) -> None:
        for stmt in ["INSERT INTO users VALUES ('x')", "UPDATE users SET active=false", "DELETE FROM users"]:
            with self.assertRaises(QueryValidationError):
                validate_readonly_query(stmt)

    # 12: Denial for administrative SQL
    def test_12_administrative_sql_denied(self) -> None:
        for stmt in ["DROP TABLE users", "ALTER TABLE users ADD COLUMN x int", "TRUNCATE logs", "VACUUM FULL"]:
            with self.assertRaises(QueryValidationError):
                validate_readonly_query(stmt)

    # 13: Denial for unknown permission / role lacking write
    def test_13_role_lacks_write_or_admin_permission(self) -> None:
        granted_perms = ROLE_PERMISSIONS[Role.READ_ONLY]
        self.assertNotIn(Permission.WRITE, granted_perms)
        self.assertNotIn(Permission.ADMIN, granted_perms)

    # 14: Denial for unknown tool
    def test_14_unknown_tool_denied(self) -> None:
        self.assertFalse(self.engine.is_tool_authorized("modify_user_role", Role.READ_ONLY))
        with self.assertRaises(AuthorizationDeniedError):
            self.engine.authorize_tool_call("modify_user_role", "sakthidb")

    # 15: Denial for privilege escalation attempts
    def test_15_privilege_escalation_denied(self) -> None:
        escalation_queries = [
            "SET ROLE postgres;",
            "SET SESSION AUTHORIZATION postgres;",
            "GRANT ALL PRIVILEGES ON ALL TABLES TO mcp_user_p;",
            "ALTER ROLE mcp_user_p SUPERUSER;",
        ]
        for q in escalation_queries:
            with self.assertRaises(QueryValidationError):
                validate_readonly_query(q)

    # 16: Denial for credential injection via tool call
    def test_16_credential_injection_via_tool_rejected(self) -> None:
        res = asyncio.run(self.server.call_tool("list_schemas", {"database": "sakthidb' --"}))
        self.assertFalse(res.is_error)
        text = res.content[0].text
        self.assertIn("AuthorizationDenied", text)
        self.assertNotIn("password", text.lower())

    # 17: Default deny behavior
    def test_17_default_deny(self) -> None:
        self.assertFalse(self.engine.is_database_authorized("some_random_db"))
        self.assertFalse(self.engine.is_tool_authorized("drop_database", Role.READ_ONLY))


if __name__ == "__main__":
    unittest.main()
