"""Automated tests for PostgreSQL MCP resources and URI templates using standard unittest."""

import unittest
import asyncio
import json
from unittest.mock import AsyncMock, patch
from mcp.server.mcpserver import MCPServer
from src.tools.postgres import register_postgres_tools
from src.resources.postgres import register_postgres_resources
from src.services.postgres import DatabaseNotConnectedError

EXPECTED_STATIC_RESOURCES = [
    "postgres://schemas",
]

EXPECTED_RESOURCE_TEMPLATES = [
    "postgres://schema/{schema_name}",
    "postgres://table/{schema_name}/{table_name}",
    "postgres://view/{schema_name}/{view_name}",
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


class TestResourceRegistration(unittest.TestCase):
    """Validate resource and resource template registration."""

    def setUp(self) -> None:
        self.server = MCPServer(name="test-server", version="0.1.0")
        register_postgres_tools(self.server)
        register_postgres_resources(self.server)

    def test_static_resource_registration(self) -> None:
        resources = asyncio.run(self.server.list_resources())
        uris = [r.uri for r in resources]

        self.assertEqual(len(resources), 1)
        self.assertEqual(uris, EXPECTED_STATIC_RESOURCES)
        self.assertEqual(resources[0].mime_type, "application/json")
        self.assertTrue(resources[0].description and len(resources[0].description.strip()) > 0)

    def test_resource_templates_registration(self) -> None:
        templates = asyncio.run(self.server.list_resource_templates())
        uri_templates = [t.uri_template for t in templates]

        self.assertEqual(len(templates), 3)
        self.assertCountEqual(uri_templates, EXPECTED_RESOURCE_TEMPLATES)
        for tmpl in templates:
            self.assertEqual(tmpl.mime_type, "application/json")
            self.assertTrue(tmpl.description and len(tmpl.description.strip()) > 0)

    def test_existing_tools_remain_registered_and_unchanged(self) -> None:
        tools = asyncio.run(self.server.list_tools())
        tool_names = [t.name for t in tools]

        self.assertEqual(len(tools), 8, f"Expected 8 tools, got {len(tools)}: {tool_names}")
        self.assertCountEqual(tool_names, EXPECTED_TOOLS)


class TestResourceResolutionAndErrorHandling(unittest.TestCase):
    """Validate resource reading, URI template resolution, and safe error envelopes."""

    def setUp(self) -> None:
        self.server = MCPServer(name="test-server", version="0.1.0")
        register_postgres_tools(self.server)
        register_postgres_resources(self.server)

    def test_read_schemas_overview_unconnected(self) -> None:
        with patch("src.services.postgres.PostgresService._get_pool", side_effect=DatabaseNotConnectedError("Offline")):
            result = asyncio.run(self.server.read_resource("postgres://schemas"))
            self.assertTrue(len(result) > 0)
            payload = json.loads(result[0].content)
            self.assertFalse(payload["success"])
            self.assertEqual(payload["error_type"], "DatabaseNotConnected")

    def test_read_schema_details_unconnected(self) -> None:
        with patch("src.services.postgres.PostgresService._get_pool", side_effect=DatabaseNotConnectedError("Offline")):
            result = asyncio.run(self.server.read_resource("postgres://schema/public"))
            self.assertTrue(len(result) > 0)
            payload = json.loads(result[0].content)
            self.assertFalse(payload["success"])
            self.assertEqual(payload["error_type"], "DatabaseNotConnected")

    def test_read_table_structure_unconnected(self) -> None:
        with patch("src.services.postgres.PostgresService._get_pool", side_effect=DatabaseNotConnectedError("Offline")):
            result = asyncio.run(self.server.read_resource("postgres://table/public/users"))
            self.assertTrue(len(result) > 0)
            payload = json.loads(result[0].content)
            self.assertFalse(payload["success"])
            self.assertEqual(payload["error_type"], "DatabaseNotConnected")

    def test_read_view_structure_unconnected(self) -> None:
        with patch("src.services.postgres.PostgresService._get_pool", side_effect=DatabaseNotConnectedError("Offline")):
            result = asyncio.run(self.server.read_resource("postgres://view/public/active_users"))
            self.assertTrue(len(result) > 0)
            payload = json.loads(result[0].content)
            self.assertFalse(payload["success"])
            self.assertEqual(payload["error_type"], "DatabaseNotConnected")

    def test_invalid_identifier_in_resource_uri(self) -> None:
        result = asyncio.run(self.server.read_resource("postgres://schema/invalid;schema"))
        self.assertTrue(len(result) > 0)
        payload = json.loads(result[0].content)
        self.assertFalse(payload["success"])
        self.assertEqual(payload["error_type"], "ValidationError")


if __name__ == "__main__":
    unittest.main()
