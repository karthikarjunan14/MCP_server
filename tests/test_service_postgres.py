"""Automated unit tests for PostgresService async multi-database connection pooling and catalog queries."""

import unittest
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from src.services.postgres import (
    PostgresService,
    DatabaseNotConnectedError,
    IdentifierValidationError,
    QueryValidationError,
)
from src.config.database import DatabaseConfig, DatabaseValidationError


class TestPostgresService(unittest.TestCase):
    """Unit tests for PostgresService logic and database operations."""

    def setUp(self) -> None:
        self.config = DatabaseConfig(alias="sakthidb", host="106.51.152.194", dbname="sakthi_db", user="mcp_user_p")
        self.service = PostgresService(configs={"sakthidb": self.config})

    def test_unconnected_service_connect_failure_raises_error(self) -> None:
        with patch("src.services.postgres.AsyncConnectionPool") as mock_pool_cls:
            mock_pool = MagicMock()
            mock_pool.open = AsyncMock(side_effect=Exception("Connection refused"))
            mock_pool_cls.return_value = mock_pool

            with self.assertRaises(DatabaseNotConnectedError) as ctx:
                asyncio.run(self.service.list_schemas(database="sakthidb"))
            self.assertIn("PostgreSQL connection to 'sakthidb' is not active", str(ctx.exception))

    def test_invalid_database_alias_raises_validation_error(self) -> None:
        with self.assertRaises(DatabaseValidationError):
            asyncio.run(self.service.list_schemas(database="unknown_database"))

    def test_successful_connect_and_disconnect(self) -> None:
        with patch("src.services.postgres.AsyncConnectionPool") as mock_pool_cls:
            mock_pool = MagicMock()
            mock_pool.closed = False
            mock_pool.open = AsyncMock()
            mock_pool.close = AsyncMock()

            # Mock connection context for ping query
            mock_conn = MagicMock()
            mock_conn.execute = AsyncMock()
            mock_conn_ctx = AsyncMock()
            mock_conn_ctx.__aenter__.return_value = mock_conn
            mock_conn_ctx.__aexit__.return_value = None
            mock_pool.connection.return_value = mock_conn_ctx

            mock_pool_cls.return_value = mock_pool

            asyncio.run(self.service.connect(database="sakthidb"))
            self.assertTrue(self.service.is_connected)

            # Test list_schemas with mocked pool
            mock_cursor = AsyncMock()
            mock_cursor.fetchall.return_value = [{"schema_name": "public"}, {"schema_name": "analytics"}]
            mock_conn.execute.return_value = mock_cursor

            res = asyncio.run(self.service.list_schemas(database="sakthidb"))
            self.assertEqual(res, {"database": "sakthidb", "schemas": ["public", "analytics"]})

            # Disconnect
            mock_pool.closed = True
            asyncio.run(self.service.disconnect())
            self.assertFalse(self.service.is_connected)

    def test_describe_table_with_mocked_results(self) -> None:
        mock_pool = MagicMock()
        mock_pool.closed = False
        self.service._pools["sakthidb"] = mock_pool

        mock_conn = MagicMock()
        mock_conn_ctx = AsyncMock()
        mock_conn_ctx.__aenter__.return_value = mock_conn
        mock_conn_ctx.__aexit__.return_value = None
        mock_pool.connection.return_value = mock_conn_ctx

        # Mock 3 execute queries: columns, constraints, indexes
        col_cursor = MagicMock()
        col_cursor.fetchall = AsyncMock(return_value=[
            {"column_name": "id", "data_type": "integer", "is_nullable": "NO", "column_default": None},
            {"column_name": "username", "data_type": "text", "is_nullable": "NO", "column_default": None},
        ])

        con_cursor = MagicMock()
        con_cursor.fetchall = AsyncMock(return_value=[
            {"constraint_name": "users_pkey", "constraint_type": "p", "definition": "PRIMARY KEY (id)"}
        ])

        idx_cursor = MagicMock()
        idx_cursor.fetchall = AsyncMock(return_value=[
            {"indexname": "idx_users_username", "indexdef": "CREATE INDEX idx_users_username ON users (username)"}
        ])

        mock_conn.execute = AsyncMock(side_effect=[col_cursor, con_cursor, idx_cursor])

        res = asyncio.run(self.service.describe_table(table_name="users", database="sakthidb", schema="public"))
        self.assertEqual(res["database"], "sakthidb")
        self.assertEqual(res["table"], "users")
        self.assertEqual(len(res["columns"]), 2)
        self.assertEqual(res["primary_key"], ["PRIMARY KEY (id)"])
        self.assertEqual(len(res["indexes"]), 1)


if __name__ == "__main__":
    unittest.main()
