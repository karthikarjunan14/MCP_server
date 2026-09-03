"""Automated unit tests for DatabaseConfig, environment parsing, and alias normalization."""

import os
import unittest
from unittest.mock import patch

from src.config.database import (
    APPROVED_DATABASE_ALIASES,
    DatabaseConfig,
    DatabaseValidationError,
    get_database_config,
    normalize_database_alias,
    parse_all_database_configs,
)


class TestDatabaseConfig(unittest.TestCase):
    """Validate DatabaseConfig loading, DSN creation, alias normalization, and credential masking."""

    def test_default_config_values(self) -> None:
        cfg = DatabaseConfig()
        self.assertEqual(cfg.host, "106.51.152.194")
        self.assertEqual(cfg.port, 8012)
        self.assertEqual(cfg.dbname, "postgres")
        self.assertEqual(cfg.user, "postgres")
        self.assertEqual(cfg.password, "")
        self.assertEqual(cfg.sslmode, "prefer")
        self.assertEqual(cfg.pool_min_size, 1)
        self.assertEqual(cfg.pool_max_size, 10)
        self.assertEqual(cfg.connect_timeout, 5.0)
        self.assertEqual(cfg.statement_timeout_ms, 30000)

    def test_database_alias_normalization(self) -> None:
        self.assertEqual(normalize_database_alias("fms"), "fms")
        self.assertEqual(normalize_database_alias("FMS"), "fms")
        self.assertEqual(normalize_database_alias("vms2"), "vms2")
        self.assertEqual(normalize_database_alias("sakthidb"), "sakthidb")
        self.assertEqual(normalize_database_alias("sakthi_db"), "sakthidb")
        self.assertEqual(normalize_database_alias("root_tracking"), "root_tracking")
        self.assertEqual(normalize_database_alias("route_tracking"), "root_tracking")
        self.assertEqual(normalize_database_alias("Root Tracking"), "root_tracking")
        self.assertEqual(normalize_database_alias("pagila"), "pagila")
        self.assertEqual(normalize_database_alias(None), "sakthidb")

    def test_invalid_database_alias_rejected(self) -> None:
        with self.assertRaises(DatabaseValidationError) as ctx:
            normalize_database_alias("invalid_database_name")
        self.assertIn("Unknown database alias 'invalid_database_name'", str(ctx.exception))
        self.assertIn("Approved databases", str(ctx.exception))

    def test_approved_database_aliases_catalog_mapping(self) -> None:
        self.assertEqual(APPROVED_DATABASE_ALIASES["fms"], "FMS")
        self.assertEqual(APPROVED_DATABASE_ALIASES["vms2"], "VMS2")
        self.assertEqual(APPROVED_DATABASE_ALIASES["sakthidb"], "sakthi_db")
        self.assertEqual(APPROVED_DATABASE_ALIASES["root_tracking"], "Root Tracking ")
        self.assertEqual(APPROVED_DATABASE_ALIASES["pagila"], "Pagila")

    def test_conninfo_and_safe_masking(self) -> None:
        cfg = DatabaseConfig(
            alias="custom",
            host="db.internal",
            port=8012,
            dbname="customers",
            user="mcp_agent",
            password="my_secret_pass",
        )
        raw_dsn = cfg.get_conninfo()
        self.assertIn("password='my_secret_pass'", raw_dsn)
        self.assertIn("default_transaction_read_only=on", raw_dsn)
        self.assertIn("statement_timeout=30000", raw_dsn)

        safe_dsn = cfg.get_safe_conninfo()
        self.assertNotIn("my_secret_pass", safe_dsn)
        self.assertIn("password='***'", safe_dsn)

        # Repr masking
        repr_str = repr(cfg)
        self.assertNotIn("my_secret_pass", repr_str)
        self.assertIn("password='***'", repr_str)

    def test_parse_all_database_configs_from_env_file(self) -> None:
        """Verify parsing of multi-block .env content across all 5 databases."""
        import tempfile
        from pathlib import Path

        mock_env_content = """
# FMS Database
POSTGRES_DB=FMS
POSTGRES_USER=mcp_fms_user
POSTGRES_PASSWORD=fms_pass_123
POSTGRES_HOST=host.docker.internal
POSTGRES_PORT=8012

# VMS2 Database
POSTGRES_DB=VMS2
POSTGRES_USER=mcp_vms2_user
POSTGRES_PASSWORD=vms2_pass_123
POSTGRES_HOST=host.docker.internal
POSTGRES_PORT=8012

# SAKTHI DB
POSTGRES_DB=sakthi_db
POSTGRES_USER=mcp_sakthi_user
POSTGRES_PASSWORD=sakthi_pass_123
POSTGRES_HOST=host.docker.internal
POSTGRES_PORT=8012

# Root Tracking
POSTGRES_DB=Root Tracking
POSTGRES_USER=mcp_root_user
POSTGRES_PASSWORD=root_pass_123
POSTGRES_HOST=host.docker.internal
POSTGRES_PORT=8012

# Pagila
POSTGRES_DB=Pagila
POSTGRES_USER=mcp_pagila_user
POSTGRES_PASSWORD=pagila_pass_123
POSTGRES_HOST=host.docker.internal
POSTGRES_PORT=8012
"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".env", delete=False, encoding="utf-8") as tf:
            tf.write(mock_env_content)
            temp_path = Path(tf.name)

        try:
            with patch.dict(os.environ, {}, clear=True):
                configs = parse_all_database_configs(env_path=temp_path)
                self.assertIn("fms", configs)
                self.assertIn("vms2", configs)
                self.assertIn("sakthidb", configs)
                self.assertIn("root_tracking", configs)
                self.assertIn("pagila", configs)

                self.assertEqual(configs["fms"].user, "mcp_fms_user")
                self.assertEqual(configs["fms"].password, "fms_pass_123")
                self.assertEqual(configs["fms"].port, 8012)
                self.assertEqual(configs["fms"].host, "host.docker.internal")
                self.assertEqual(configs["fms"].dbname, "FMS")

                self.assertEqual(configs["vms2"].dbname, "VMS2")
                self.assertEqual(configs["sakthidb"].dbname, "sakthi_db")
                self.assertEqual(configs["root_tracking"].dbname, "Root Tracking ")
                self.assertEqual(configs["pagila"].dbname, "Pagila")
        finally:
            if temp_path.exists():
                temp_path.unlink()

    def test_parse_prefixed_environment_variables(self) -> None:
        """Verify parsing of prefixed environment variables when .env is absent."""
        from pathlib import Path

        env_patch = {
            "FMS_DB_HOST": "fms.db.internal",
            "FMS_DB_PORT": "8012",
            "FMS_DB_USER": "fms_admin",
            "FMS_DB_PASSWORD": "secret_fms_pwd",
            "POSTGRES_POOL_MIN_SIZE": "2",
            "POSTGRES_POOL_MAX_SIZE": "15",
            "POSTGRES_CONNECT_TIMEOUT": "7.5",
            "POSTGRES_STATEMENT_TIMEOUT": "45000",
        }
        with patch.dict(os.environ, env_patch, clear=False):
            # Point to non-existent path to force prefix parsing fallback
            configs = parse_all_database_configs(env_path=Path("/non/existent/.env"))
            self.assertEqual(configs["fms"].host, "fms.db.internal")
            self.assertEqual(configs["fms"].port, 8012)
            self.assertEqual(configs["fms"].user, "fms_admin")
            self.assertEqual(configs["fms"].password, "secret_fms_pwd")
            self.assertEqual(configs["fms"].pool_min_size, 2)
            self.assertEqual(configs["fms"].pool_max_size, 15)
            self.assertEqual(configs["fms"].connect_timeout, 7.5)
            self.assertEqual(configs["fms"].statement_timeout_ms, 45000)

    def test_database_config_from_env_factory(self) -> None:
        """Verify DatabaseConfig.from_env constructor with active environment."""
        env_patch = {
            "POSTGRES_HOST": "custom.postgres.local",
            "POSTGRES_PORT": "8012",
            "POSTGRES_DB": "test_db",
            "POSTGRES_USER": "test_user",
            "POSTGRES_PASSWORD": "test_password",
            "POSTGRES_SSLMODE": "require",
            "POSTGRES_POOL_MIN_SIZE": "3",
            "POSTGRES_POOL_MAX_SIZE": "20",
            "POSTGRES_CONNECT_TIMEOUT": "10.0",
            "POSTGRES_STATEMENT_TIMEOUT": "60000",
        }
        with patch.dict(os.environ, env_patch, clear=False):
            cfg = DatabaseConfig.from_env(alias="custom")
            self.assertEqual(cfg.alias, "custom")
            self.assertEqual(cfg.host, "custom.postgres.local")
            self.assertEqual(cfg.port, 8012)
            self.assertEqual(cfg.dbname, "test_db")
            self.assertEqual(cfg.user, "test_user")
            self.assertEqual(cfg.password, "test_password")
            self.assertEqual(cfg.sslmode, "require")
            self.assertEqual(cfg.pool_min_size, 3)
            self.assertEqual(cfg.pool_max_size, 20)
            self.assertEqual(cfg.connect_timeout, 10.0)
            self.assertEqual(cfg.statement_timeout_ms, 60000)

    def test_get_database_config_helper(self) -> None:
        """Verify get_database_config factory resolution."""
        cfg = get_database_config("sakthi_db")
        self.assertEqual(cfg.alias, "sakthidb")
        self.assertEqual(cfg.dbname, "sakthi_db")


if __name__ == "__main__":
    unittest.main()
