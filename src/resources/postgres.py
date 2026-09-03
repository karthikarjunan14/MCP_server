"""PostgreSQL MCP Resource Definitions."""

import inspect
import json
from typing import Any
from mcp.server.mcpserver import MCPServer
from src.config.database import DatabaseValidationError
from src.services.postgres import (
    DatabaseNotConnectedError,
    IdentifierValidationError,
    PostgresServiceError,
    postgres_service,
)


async def _handle_resource_call(func: Any, *args: Any, **kwargs: Any) -> str:
    """Safely execute service layer call and return serialized JSON envelope."""
    try:
        if inspect.iscoroutinefunction(func):
            data = await func(*args, **kwargs)
        else:
            data = func(*args, **kwargs)
        return json.dumps({"success": True, "data": data}, indent=2)
    except DatabaseValidationError as exc:
        return json.dumps({"success": False, "error_type": "DatabaseValidationError", "error": str(exc)}, indent=2)
    except IdentifierValidationError as exc:
        return json.dumps({"success": False, "error_type": "ValidationError", "error": str(exc)}, indent=2)
    except DatabaseNotConnectedError as exc:
        return json.dumps({"success": False, "error_type": "DatabaseNotConnected", "error": str(exc)}, indent=2)
    except PostgresServiceError as exc:
        return json.dumps({"success": False, "error_type": "PostgresError", "error": str(exc)}, indent=2)
    except Exception as exc:
        return json.dumps({"success": False, "error_type": "UnexpectedError", "error": f"An unexpected error occurred: {exc}"}, indent=2)


def register_postgres_resources(server: MCPServer) -> None:
    """Register PostgreSQL read-only resources and resource templates on the MCP server."""

    @server.resource(
        "postgres://schemas",
        name="postgres_schemas_overview",
        description="Read-only overview of available PostgreSQL schemas for default database.",
        mime_type="application/json",
    )
    async def get_schemas_overview() -> str:
        """Expose list of available PostgreSQL schemas for default database."""
        return await _handle_resource_call(postgres_service.list_schemas, database="sakthidb")

    @server.resource(
        "postgres://schema/{schema_name}",
        name="postgres_schema_details",
        description="Read-only schema information and database objects for a specified schema in default database.",
        mime_type="application/json",
    )
    async def get_schema_details(schema_name: str) -> str:
        """Expose schema details for a specific schema."""
        return await _handle_resource_call(postgres_service.get_schema_details, database="sakthidb", schema=schema_name)

    @server.resource(
        "postgres://table/{schema_name}/{table_name}",
        name="postgres_table_structure",
        description="Read-only structural metadata (columns, data types, constraints, keys) for a PostgreSQL table.",
        mime_type="application/json",
    )
    async def get_table_structure(schema_name: str, table_name: str) -> str:
        """Expose structural metadata for a specific table."""
        return await _handle_resource_call(
            postgres_service.describe_table,
            table_name=table_name,
            database="sakthidb",
            schema=schema_name,
        )

    @server.resource(
        "postgres://view/{schema_name}/{view_name}",
        name="postgres_view_structure",
        description="Read-only structural metadata and data types for a PostgreSQL view.",
        mime_type="application/json",
    )
    async def get_view_structure(schema_name: str, view_name: str) -> str:
        """Expose structural metadata for a specific view."""
        return await _handle_resource_call(
            postgres_service.describe_view,
            view_name=view_name,
            database="sakthidb",
            schema=schema_name,
        )
