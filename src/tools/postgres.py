"""PostgreSQL Read-Only MCP Tool Definitions with Authorization and Audit Logging."""

import time
import inspect
import logging
from typing import Any
from mcp.server.mcpserver import MCPServer
from src.config.database import DatabaseValidationError
from src.services.authz import AuthorizationDeniedError, authz_engine
from src.services.postgres import (
    DatabaseNotConnectedError,
    IdentifierValidationError,
    PostgresServiceError,
    QueryValidationError,
    postgres_service,
)
from src.utils.logger import AuditEvent, audit_log, generate_correlation_id


async def _handle_service_call(
    func: Any,
    tool_name: str,
    database: str = "sakthidb",
    *args: Any,
    **kwargs: Any,
) -> dict[str, Any]:
    """Safely authorize, execute service layer call, audit event, and return structured envelope."""
    corr_id = generate_correlation_id()
    start_time = time.perf_counter()

    audit_log(
        AuditEvent.TOOL_START,
        level=logging.INFO,
        correlation_id=corr_id,
        tool=tool_name,
        database=database,
    )

    try:
        auth_db = authz_engine.authorize_tool_call(tool_name, database, correlation_id=corr_id)
        if inspect.iscoroutinefunction(func):
            data = await func(database=auth_db, *args, **kwargs)
        else:
            data = func(database=auth_db, *args, **kwargs)

        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        audit_log(
            AuditEvent.TOOL_SUCCESS,
            level=logging.INFO,
            correlation_id=corr_id,
            tool=tool_name,
            database=auth_db,
            duration_ms=duration_ms,
            status="success",
        )
        return {"success": True, "data": data}

    except AuthorizationDeniedError as exc:
        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        audit_log(
            AuditEvent.TOOL_FAILURE,
            level=logging.WARNING,
            correlation_id=corr_id,
            tool=tool_name,
            database=database,
            duration_ms=duration_ms,
            error_type="AuthorizationDenied",
        )
        return {"success": False, "error_type": "AuthorizationDenied", "error": str(exc)}

    except DatabaseValidationError as exc:
        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        audit_log(
            AuditEvent.TOOL_FAILURE,
            level=logging.WARNING,
            correlation_id=corr_id,
            tool=tool_name,
            database=database,
            duration_ms=duration_ms,
            error_type="DatabaseValidationError",
        )
        return {"success": False, "error_type": "DatabaseValidationError", "error": str(exc)}

    except IdentifierValidationError as exc:
        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        audit_log(
            AuditEvent.SECURITY_VALIDATION_FAILURE,
            level=logging.WARNING,
            correlation_id=corr_id,
            tool=tool_name,
            database=database,
            duration_ms=duration_ms,
            error_type="IdentifierValidationError",
        )
        return {"success": False, "error_type": "ValidationError", "error": str(exc)}

    except QueryValidationError as exc:
        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        audit_log(
            AuditEvent.READONLY_QUERY_REJECTED,
            level=logging.WARNING,
            correlation_id=corr_id,
            tool=tool_name,
            database=database,
            duration_ms=duration_ms,
            error_type="QueryValidationError",
            reason="unsafe_query_structure",
        )
        return {"success": False, "error_type": "SecurityValidationError", "error": str(exc)}

    except DatabaseNotConnectedError as exc:
        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        audit_log(
            AuditEvent.DATABASE_FAILURE,
            level=logging.ERROR,
            correlation_id=corr_id,
            tool=tool_name,
            database=database,
            duration_ms=duration_ms,
            error_type="DatabaseNotConnected",
        )
        return {"success": False, "error_type": "DatabaseNotConnected", "error": str(exc)}

    except PostgresServiceError as exc:
        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        audit_log(
            AuditEvent.TOOL_FAILURE,
            level=logging.ERROR,
            correlation_id=corr_id,
            tool=tool_name,
            database=database,
            duration_ms=duration_ms,
            error_type="PostgresError",
        )
        return {"success": False, "error_type": "PostgresError", "error": str(exc)}

    except Exception as exc:
        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        audit_log(
            AuditEvent.TOOL_FAILURE,
            level=logging.ERROR,
            correlation_id=corr_id,
            tool=tool_name,
            database=database,
            duration_ms=duration_ms,
            error_type="UnexpectedError",
        )
        return {"success": False, "error_type": "UnexpectedError", "error": f"An unexpected error occurred: {exc}"}


def register_postgres_tools(server: MCPServer) -> None:
    """Register the 8 read-only PostgreSQL tools on the MCP server instance with authorization and audit logging."""

    @server.tool(
        name="list_schemas",
        description="Return available PostgreSQL schemas in the selected database (fms, vms2, sakthidb, root_tracking, pagila). Read-only operation.",
    )
    async def list_schemas(database: str = "sakthidb") -> dict[str, Any]:
        """List all available database schemas.

        Args:
            database: Target database alias ('fms', 'vms2', 'sakthidb', 'root_tracking', 'pagila').
        """
        return await _handle_service_call(postgres_service.list_schemas, "list_schemas", database=database)

    @server.tool(
        name="list_tables",
        description="List tables available in a specified schema for the selected database. Read-only operation.",
    )
    async def list_tables(database: str = "sakthidb", schema: str = "public") -> dict[str, Any]:
        """List tables in a given schema.

        Args:
            database: Target database alias ('fms', 'vms2', 'sakthidb', 'root_tracking', 'pagila').
            schema: Schema identifier (default: 'public').
        """
        return await _handle_service_call(
            postgres_service.list_tables,
            "list_tables",
            database=database,
            schema=schema,
        )

    @server.tool(
        name="describe_table",
        description="Return structural metadata (columns, types, constraints, keys) for a table in the selected database.",
    )
    async def describe_table(
        table_name: str,
        database: str = "sakthidb",
        schema: str = "public",
    ) -> dict[str, Any]:
        """Describe structural metadata for a table.

        Args:
            table_name: Table identifier.
            database: Target database alias ('fms', 'vms2', 'sakthidb', 'root_tracking', 'pagila').
            schema: Schema identifier (default: 'public').
        """
        return await _handle_service_call(
            postgres_service.describe_table,
            "describe_table",
            database=database,
            table_name=table_name,
            schema=schema,
        )

    @server.tool(
        name="get_table_data",
        description="Retrieve controlled, paginated rows from a table in the selected database with enforced limits.",
    )
    async def get_table_data(
        table_name: str,
        database: str = "sakthidb",
        schema: str = "public",
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Retrieve rows from a table.

        Args:
            table_name: Table identifier.
            database: Target database alias ('fms', 'vms2', 'sakthidb', 'root_tracking', 'pagila').
            schema: Schema identifier (default: 'public').
            limit: Maximum rows to return (default: 50, maximum: 1000).
            offset: Number of rows to skip (default: 0).
        """
        return await _handle_service_call(
            postgres_service.get_table_data,
            "get_table_data",
            database=database,
            table_name=table_name,
            schema=schema,
            limit=limit,
            offset=offset,
        )

    @server.tool(
        name="get_table_stats",
        description="Return safe, read-only catalog statistics (approximate row count, size metrics) for a table.",
    )
    async def get_table_stats(
        table_name: str,
        database: str = "sakthidb",
        schema: str = "public",
    ) -> dict[str, Any]:
        """Retrieve table statistics from PostgreSQL catalogs.

        Args:
            table_name: Table identifier.
            database: Target database alias ('fms', 'vms2', 'sakthidb', 'root_tracking', 'pagila').
            schema: Schema identifier (default: 'public').
        """
        return await _handle_service_call(
            postgres_service.get_table_stats,
            "get_table_stats",
            database=database,
            table_name=table_name,
            schema=schema,
        )

    @server.tool(
        name="execute_readonly_query",
        description="Execute a strictly validated read-only SQL query (SELECT, WITH, EXPLAIN) against the selected database. Disallows mutations, DDL, and admin operations.",
    )
    async def execute_readonly_query(
        query: str,
        database: str = "sakthidb",
        limit: int = 100,
    ) -> dict[str, Any]:
        """Execute a read-only SQL query with safety constraints.

        Args:
            query: Read-only SQL query string.
            database: Target database alias ('fms', 'vms2', 'sakthidb', 'root_tracking', 'pagila').
            limit: Maximum row count to return (default: 100, maximum: 1000).
        """
        return await _handle_service_call(
            postgres_service.execute_readonly_query,
            "execute_readonly_query",
            database=database,
            query=query,
            limit=limit,
        )

    @server.tool(
        name="list_views",
        description="List PostgreSQL views available in a specified schema for the selected database. Read-only operation.",
    )
    async def list_views(database: str = "sakthidb", schema: str = "public") -> dict[str, Any]:
        """List views in a given schema.

        Args:
            database: Target database alias ('fms', 'vms2', 'sakthidb', 'root_tracking', 'pagila').
            schema: Schema identifier (default: 'public').
        """
        return await _handle_service_call(
            postgres_service.list_views,
            "list_views",
            database=database,
            schema=schema,
        )

    @server.tool(
        name="describe_view",
        description="Return structural column metadata and data types for a PostgreSQL view in the selected database.",
    )
    async def describe_view(
        view_name: str,
        database: str = "sakthidb",
        schema: str = "public",
    ) -> dict[str, Any]:
        """Describe structural metadata for a view.

        Args:
            view_name: View identifier.
            database: Target database alias ('fms', 'vms2', 'sakthidb', 'root_tracking', 'pagila').
            schema: Schema identifier (default: 'public').
        """
        return await _handle_service_call(
            postgres_service.describe_view,
            "describe_view",
            database=database,
            view_name=view_name,
            schema=schema,
        )
