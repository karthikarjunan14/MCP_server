"""PostgreSQL Service Layer, Multi-Database Connection Pooling, and SQL Validation Engine."""

import re
import sys
import logging
from typing import Any
from psycopg import AsyncConnection, sql
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from src.config.database import (
    APPROVED_DATABASE_ALIASES,
    DatabaseConfig,
    DatabaseValidationError,
    get_database_config,
    normalize_database_alias,
    parse_all_database_configs,
)
from src.utils.logger import AuditEvent, audit_log, logger


class PostgresServiceError(Exception):
    """Base exception for PostgreSQL service errors."""
    pass


class DatabaseNotConnectedError(PostgresServiceError):
    """Raised when an operation is attempted without an active database connection."""
    pass


class IdentifierValidationError(PostgresServiceError):
    """Raised when a SQL identifier fails validation."""
    pass


class QueryValidationError(PostgresServiceError):
    """Raised when a query violates read-only security constraints."""
    pass


# PostgreSQL valid identifier pattern (unquoted identifier format)
# Max identifier length in standard PostgreSQL is 63 bytes
IDENTIFIER_REGEX = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_$]*$")
MAX_IDENTIFIER_LENGTH = 63

# Default limits
DEFAULT_ROW_LIMIT = 50
MAX_ROW_LIMIT = 1000
MAX_QUERY_LENGTH = 10000

# Strict disallowed keywords for read-only query policy
FORBIDDEN_SQL_KEYWORDS = {
    "INSERT",
    "UPDATE",
    "DELETE",
    "MERGE",
    "DROP",
    "ALTER",
    "TRUNCATE",
    "CREATE",
    "GRANT",
    "REVOKE",
    "COMMENT",
    "VACUUM",
    "ANALYZE",
    "BEGIN",
    "COMMIT",
    "ROLLBACK",
    "SAVEPOINT",
    "SET",
    "LOCK",
    "CALL",
    "DO",
    "EXECUTE",
    "PREPARE",
    "DEALLOCATE",
    "COPY",
    "REINDEX",
    "REFRESH",
    "CLUSTER",
    "SECURITY",
}


def validate_identifier(name: str, param_name: str = "identifier") -> str:
    """Validate a PostgreSQL identifier (schema, table, view, or column name).

    Args:
        name: The identifier string to validate.
        param_name: Name of parameter for descriptive error messages.

    Returns:
        The validated identifier.

    Raises:
        IdentifierValidationError: If identifier is invalid or exceeds length.
    """
    if not isinstance(name, str) or not name.strip():
        raise IdentifierValidationError(f"Invalid {param_name}: Identifier cannot be empty.")

    cleaned = name.strip()

    if len(cleaned) > MAX_IDENTIFIER_LENGTH:
        raise IdentifierValidationError(
            f"Invalid {param_name}: Length exceeds maximum allowed ({MAX_IDENTIFIER_LENGTH} characters)."
        )

    if not IDENTIFIER_REGEX.match(cleaned):
        raise IdentifierValidationError(
            f"Invalid {param_name}: '{cleaned}' contains invalid characters. "
            "Identifiers must start with a letter/underscore and contain only alphanumeric characters, underscores, or dollar signs."
        )

    return cleaned


def validate_limit(limit: int, default: int = DEFAULT_ROW_LIMIT, max_limit: int = MAX_ROW_LIMIT) -> int:
    """Validate and clamp a row limit.

    Args:
        limit: Requested row limit.
        default: Default limit if unspecified.
        max_limit: Maximum allowed row limit.

    Returns:
        Validated limit between 1 and max_limit.
    """
    if not isinstance(limit, int) or limit < 1:
        return default
    return min(limit, max_limit)


def _strip_sql_comments(sql: str) -> str:
    """Remove single-line and multi-line comments from SQL text."""
    no_single = re.sub(r"--[^\n]*", " ", sql)
    no_multi = re.sub(r"/\*.*?\*/", " ", no_single, flags=re.DOTALL)
    return no_multi.strip()


def validate_readonly_query(query: str) -> str:
    """Validate that a SQL statement is strictly read-only.

    Args:
        query: Raw SQL query string.

    Returns:
        Cleaned, validated query string.

    Raises:
        QueryValidationError: If query violates read-only rules or is malformed.
    """
    if not isinstance(query, str) or not query.strip():
        raise QueryValidationError("Query cannot be empty.")

    if len(query) > MAX_QUERY_LENGTH:
        raise QueryValidationError(
            f"Query exceeds maximum allowed length ({MAX_QUERY_LENGTH} characters)."
        )

    cleaned = _strip_sql_comments(query).strip()

    if not cleaned:
        raise QueryValidationError("Query contains no executable statements.")

    statements = [s.strip() for s in cleaned.split(";") if s.strip()]
    if len(statements) > 1:
        raise QueryValidationError("Multiple SQL statements in a single query are not allowed.")

    single_statement = statements[0]

    tokens = re.findall(r"\b[A-Za-z_]+\b", single_statement)
    if not tokens:
        raise QueryValidationError("Unable to parse SQL statement tokens.")

    first_keyword = tokens[0].upper()

    allowed_lead_keywords = {"SELECT", "WITH", "EXPLAIN", "SHOW"}
    if first_keyword not in allowed_lead_keywords:
        raise QueryValidationError(
            f"Query starts with forbidden keyword '{first_keyword}'. "
            f"Only read operations ({', '.join(sorted(allowed_lead_keywords))}) are permitted."
        )

    upper_tokens = {t.upper() for t in tokens}
    forbidden_present = upper_tokens.intersection(FORBIDDEN_SQL_KEYWORDS)
    if forbidden_present:
        raise QueryValidationError(
            f"Query contains forbidden SQL operation(s): {', '.join(sorted(forbidden_present))}."
        )

    return single_statement


class PostgresService:
    """Service layer managing multi-database connection pooling and executing read-only catalog queries."""

    def __init__(self, configs: dict[str, DatabaseConfig] | None = None) -> None:
        self._configs: dict[str, DatabaseConfig] = configs if configs is not None else parse_all_database_configs()
        self._pools: dict[str, AsyncConnectionPool] = {}

    @property
    def is_connected(self) -> bool:
        """Return True if at least one connection pool is active and open."""
        return any(pool is not None and not pool.closed for pool in self._pools.values())

    async def connect(self, database: str | None = None) -> None:
        """Initialize connection pool(s) for specified or all configured databases."""
        target_aliases = [normalize_database_alias(database)] if database else list(self._configs.keys())

        for alias in target_aliases:
            cfg = self._configs.get(alias)
            if not cfg:
                cfg = get_database_config(alias)
                self._configs[alias] = cfg

            if alias in self._pools and not self._pools[alias].closed:
                continue

            conninfo = cfg.get_conninfo()
            try:
                pool = AsyncConnectionPool(
                    conninfo=conninfo,
                    min_size=cfg.pool_min_size,
                    max_size=cfg.pool_max_size,
                    timeout=cfg.connect_timeout,
                    kwargs={"row_factory": dict_row, "autocommit": True},
                    open=False,
                )
                await pool.open(wait=True, timeout=cfg.connect_timeout)

                # Health ping check
                async with pool.connection() as conn:
                    await conn.execute("SELECT 1")

                self._pools[alias] = pool
                audit_log(AuditEvent.DATABASE_CONNECT, level=logging.INFO, database=alias, status="connected")
            except Exception as exc:
                self._pools.pop(alias, None)
                audit_log(
                    AuditEvent.DATABASE_FAILURE,
                    level=logging.WARNING,
                    database=alias,
                    error_type=type(exc).__name__,
                )
                if database:
                    raise DatabaseNotConnectedError(
                        f"Failed to connect to database '{alias}': {exc}. "
                        "Ensure database is accessible and credentials in .env are correct."
                    ) from exc

    async def disconnect(self) -> None:
        """Close all connection pools and release resources."""
        for alias, pool in list(self._pools.items()):
            try:
                await pool.close()
            except Exception:
                pass
        self._pools.clear()
        audit_log(AuditEvent.DATABASE_DISCONNECT, level=logging.INFO, status="all_pools_closed")

    async def _get_pool(self, database: str = "sakthidb") -> AsyncConnectionPool:
        """Internal helper resolving and returning active connection pool for database alias."""
        alias = normalize_database_alias(database)
        pool = self._pools.get(alias)

        if pool is None or pool.closed:
            cfg = self._configs.get(alias) or get_database_config(alias)
            self._configs[alias] = cfg
            try:
                new_pool = AsyncConnectionPool(
                    conninfo=cfg.get_conninfo(),
                    min_size=cfg.pool_min_size,
                    max_size=cfg.pool_max_size,
                    timeout=cfg.connect_timeout,
                    kwargs={"row_factory": dict_row, "autocommit": True},
                    open=False,
                )
                await new_pool.open(wait=True, timeout=cfg.connect_timeout)
                self._pools[alias] = new_pool
                pool = new_pool
            except Exception as exc:
                raise DatabaseNotConnectedError(
                    f"PostgreSQL connection to '{alias}' is not active: {exc}. "
                    "Ensure the database server is running and configured via .env."
                ) from exc

        return pool

    async def list_schemas(self, database: str = "sakthidb") -> dict[str, Any]:
        """List all available non-internal PostgreSQL schemas for the selected database."""
        alias = normalize_database_alias(database)
        pool = await self._get_pool(alias)

        query = """
            SELECT schema_name
            FROM information_schema.schemata
            WHERE schema_name NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
            ORDER BY schema_name;
        """
        async with pool.connection() as conn:
            cursor = await conn.execute(query)
            rows = await cursor.fetchall()
            schemas = [r["schema_name"] for r in rows]
            return {"database": alias, "schemas": schemas}

    async def get_schema_details(self, database: str = "sakthidb", schema: str = "public") -> dict[str, Any]:
        """Retrieve schema overview with registered tables and views for the selected database."""
        alias = normalize_database_alias(database)
        validated_schema = validate_identifier(schema, "schema")
        pool = await self._get_pool(alias)

        query = """
            SELECT table_name, table_type
            FROM information_schema.tables
            WHERE table_schema = %s
            ORDER BY table_name;
        """
        async with pool.connection() as conn:
            cursor = await conn.execute(query, (validated_schema,))
            rows = await cursor.fetchall()
            tables = [r["table_name"] for r in rows if r["table_type"] == "BASE TABLE"]
            views = [r["table_name"] for r in rows if r["table_type"] in ("VIEW", "FOREIGN TABLE")]
            return {
                "database": alias,
                "schema": validated_schema,
                "tables": tables,
                "views": views,
            }

    async def list_tables(self, database: str = "sakthidb", schema: str = "public") -> dict[str, Any]:
        """List base tables in a specified schema for the selected database."""
        alias = normalize_database_alias(database)
        validated_schema = validate_identifier(schema, "schema")
        pool = await self._get_pool(alias)

        query = """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = %s AND table_type = 'BASE TABLE'
            ORDER BY table_name;
        """
        async with pool.connection() as conn:
            cursor = await conn.execute(query, (validated_schema,))
            rows = await cursor.fetchall()
            return {
                "database": alias,
                "schema": validated_schema,
                "tables": [r["table_name"] for r in rows],
            }

    async def describe_table(
        self,
        table_name: str,
        database: str = "sakthidb",
        schema: str = "public",
    ) -> dict[str, Any]:
        """Retrieve structural metadata for a table (columns, keys, constraints, indexes)."""
        alias = normalize_database_alias(database)
        validated_schema = validate_identifier(schema, "schema")
        validated_table = validate_identifier(table_name, "table_name")
        pool = await self._get_pool(alias)

        cols_query = """
            SELECT column_name, data_type, is_nullable, column_default
            FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s
            ORDER BY ordinal_position;
        """
        constraints_query = """
            SELECT
                con.conname AS constraint_name,
                con.contype AS constraint_type,
                pg_get_constraintdef(con.oid) AS definition
            FROM pg_constraint con
            JOIN pg_class rel ON rel.oid = con.conrelid
            JOIN pg_namespace nsp ON nsp.oid = rel.relnamespace
            WHERE nsp.nspname = %s AND rel.relname = %s;
        """
        indexes_query = """
            SELECT indexname, indexdef
            FROM pg_indexes
            WHERE schemaname = %s AND tablename = %s;
        """

        async with pool.connection() as conn:
            c_cur = await conn.execute(cols_query, (validated_schema, validated_table))
            columns = await c_cur.fetchall()

            con_cur = await conn.execute(constraints_query, (validated_schema, validated_table))
            constraints = await con_cur.fetchall()

            idx_cur = await conn.execute(indexes_query, (validated_schema, validated_table))
            indexes = await idx_cur.fetchall()

            primary_keys = [c["definition"] for c in constraints if c["constraint_type"] == "p"]
            foreign_keys = [c["definition"] for c in constraints if c["constraint_type"] == "f"]

            return {
                "database": alias,
                "schema": validated_schema,
                "table": validated_table,
                "columns": columns,
                "primary_key": primary_keys,
                "foreign_keys": foreign_keys,
                "indexes": indexes,
            }

    async def get_table_data(
        self,
        table_name: str,
        database: str = "sakthidb",
        schema: str = "public",
        limit: int = DEFAULT_ROW_LIMIT,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Retrieve rows from a table with enforced limit and offset."""
        alias = normalize_database_alias(database)
        validated_schema = validate_identifier(schema, "schema")
        validated_table = validate_identifier(table_name, "table_name")
        enforced_limit = validate_limit(limit)
        enforced_offset = max(0, offset) if isinstance(offset, int) else 0
        pool = await self._get_pool(alias)

        query = f'SELECT * FROM "{validated_schema}"."{validated_table}" LIMIT %s OFFSET %s;'

        async with pool.connection() as conn:
            cursor = await conn.execute(query, (enforced_limit, enforced_offset))
            rows = await cursor.fetchall()
            return {
                "database": alias,
                "schema": validated_schema,
                "table": validated_table,
                "limit": enforced_limit,
                "offset": enforced_offset,
                "rows": rows,
                "row_count": len(rows),
            }

    async def get_table_stats(
        self,
        table_name: str,
        database: str = "sakthidb",
        schema: str = "public",
    ) -> dict[str, Any]:
        """Retrieve catalog statistics for a table."""
        alias = normalize_database_alias(database)
        validated_schema = validate_identifier(schema, "schema")
        validated_table = validate_identifier(table_name, "table_name")
        pool = await self._get_pool(alias)

        query = """
            SELECT
                c.reltuples::bigint AS approx_row_count,
                pg_total_relation_size(c.oid) AS total_size_bytes,
                pg_indexes_size(c.oid) AS index_size_bytes
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = %s AND c.relname = %s;
        """
        async with pool.connection() as conn:
            cursor = await conn.execute(query, (validated_schema, validated_table))
            row = await cursor.fetchone()
            if row:
                return {
                    "database": alias,
                    "schema": validated_schema,
                    "table": validated_table,
                    "approx_row_count": row.get("approx_row_count", 0),
                    "total_size_bytes": row.get("total_size_bytes", 0),
                    "index_size_bytes": row.get("index_size_bytes", 0),
                }
            return {
                "database": alias,
                "schema": validated_schema,
                "table": validated_table,
                "approx_row_count": 0,
                "total_size_bytes": 0,
                "index_size_bytes": 0,
            }

    async def execute_readonly_query(
        self,
        query: str,
        database: str = "sakthidb",
        limit: int = 100,
    ) -> dict[str, Any]:
        """Execute a validated read-only SQL query with limit bounds on the selected database."""
        alias = normalize_database_alias(database)
        validated_query = validate_readonly_query(query)
        enforced_limit = validate_limit(limit)
        pool = await self._get_pool(alias)

        # Classify query lead token safely
        lead_match = re.match(r"^\s*([A-Za-z]+)", validated_query)
        lead_cat = lead_match.group(1).upper() if lead_match else "SELECT"

        wrapped_query = f"SELECT * FROM ({validated_query}) AS _readonly_subquery LIMIT %s;"

        async with pool.connection() as conn:
            cursor = await conn.execute(wrapped_query, (enforced_limit,))
            rows = await cursor.fetchall()
            columns = [desc.name for desc in cursor.description] if cursor.description else []
            audit_log(
                AuditEvent.READONLY_QUERY_ALLOWED,
                level=logging.INFO,
                database=alias,
                category=lead_cat,
                limit=enforced_limit,
                row_count=len(rows),
            )
            return {
                "database": alias,
                "query": validated_query,
                "limit": enforced_limit,
                "columns": columns,
                "rows": rows,
                "row_count": len(rows),
            }

    async def list_views(self, database: str = "sakthidb", schema: str = "public") -> dict[str, Any]:
        """List views in a specified schema for the selected database."""
        alias = normalize_database_alias(database)
        validated_schema = validate_identifier(schema, "schema")
        pool = await self._get_pool(alias)

        query = """
            SELECT table_name AS view_name
            FROM information_schema.views
            WHERE table_schema = %s
            ORDER BY view_name;
        """
        async with pool.connection() as conn:
            cursor = await conn.execute(query, (validated_schema,))
            rows = await cursor.fetchall()
            return {
                "database": alias,
                "schema": validated_schema,
                "views": [r["view_name"] for r in rows],
            }

    async def describe_view(
        self,
        view_name: str,
        database: str = "sakthidb",
        schema: str = "public",
    ) -> dict[str, Any]:
        """Retrieve structural metadata for a view in the selected database."""
        alias = normalize_database_alias(database)
        validated_schema = validate_identifier(schema, "schema")
        validated_view = validate_identifier(view_name, "view_name")
        pool = await self._get_pool(alias)

        query = """
            SELECT column_name, data_type, is_nullable
            FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s
            ORDER BY ordinal_position;
        """
        async with pool.connection() as conn:
            cursor = await conn.execute(query, (validated_schema, validated_view))
            columns = await cursor.fetchall()
            return {
                "database": alias,
                "schema": validated_schema,
                "view": validated_view,
                "columns": columns,
            }


# Singleton service instance for application lifecycle
postgres_service = PostgresService()
