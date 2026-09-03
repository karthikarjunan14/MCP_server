"""PostgreSQL Database and Connection Pool Configuration."""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Automatically load .env file if present in project root
try:
    from dotenv import load_dotenv

    _ENV_PATH = Path(__file__).resolve().parent.parent.parent / ".env"
    if _ENV_PATH.exists():
        load_dotenv(dotenv_path=_ENV_PATH)
    else:
        load_dotenv()
except ImportError:
    pass


class DatabaseValidationError(Exception):
    """Raised when an unknown or invalid database alias is provided."""
    pass


# Canonical approved database aliases to actual catalog names
APPROVED_DATABASE_ALIASES: dict[str, str] = {
    "fms": "FMS",
    "vms2": "VMS2",
    "sakthidb": "sakthi_db",
    "root_tracking": "Root Tracking ",
    "pagila": "Pagila",
}


def normalize_database_alias(alias: str | None) -> str:
    """Validate and normalize a user-supplied database alias.

    Args:
        alias: Database alias (e.g. 'fms', 'vms2', 'sakthidb', 'root_tracking', 'pagila').

    Returns:
        Normalized canonical database alias key.

    Raises:
        DatabaseValidationError: If database alias is not in approved list.
    """
    if not alias or not isinstance(alias, str):
        return "sakthidb"

    cleaned = alias.strip().lower().replace("-", "_").replace(" ", "_")

    # Handle common variants
    if cleaned in ("sakthi_db", "sakthi"):
        cleaned = "sakthidb"
    elif cleaned in ("route_tracking", "routetracking", "root_tracking", "roottracking"):
        cleaned = "root_tracking"

    if cleaned not in APPROVED_DATABASE_ALIASES:
        valid_keys = ", ".join(sorted(APPROVED_DATABASE_ALIASES.keys()))
        raise DatabaseValidationError(
            f"Unknown database alias '{alias}'. Approved databases are: {valid_keys}."
        )

    return cleaned


@dataclass(frozen=True)
class DatabaseConfig:
    """PostgreSQL connection and connection pool configuration."""

    alias: str = "default"
    host: str = "106.51.152.194"
    port: int = 8012
    dbname: str = "postgres"
    user: str = "postgres"
    password: str = ""
    sslmode: str = "prefer"
    database_url: str = ""

    # Pool & Timeout parameters
    pool_min_size: int = 1
    pool_max_size: int = 10
    connect_timeout: float = 5.0
    statement_timeout_ms: int = 30000

    @classmethod
    def from_env(cls, alias: str = "default") -> "DatabaseConfig":
        """Construct DatabaseConfig from active environment variables."""
        db_url = os.getenv(f"{alias.upper()}_DATABASE_URL") or os.getenv("DATABASE_URL") or ""

        def _get_int(key: str, default: int) -> int:
            val = os.getenv(key)
            if val is not None and val.strip().isdigit():
                return int(val.strip())
            return default

        def _get_float(key: str, default: float) -> float:
            val = os.getenv(key)
            if val is not None:
                try:
                    return float(val.strip())
                except ValueError:
                    pass
            return default

        return cls(
            alias=alias,
            host=os.getenv("POSTGRES_HOST", "106.51.152.194").strip(),
            port=_get_int("POSTGRES_PORT", 8012),
            dbname=os.getenv("POSTGRES_DB", "postgres").strip(),
            user=os.getenv("POSTGRES_USER", "postgres").strip(),
            password=os.getenv("POSTGRES_PASSWORD", ""),
            sslmode=os.getenv("POSTGRES_SSLMODE", "prefer").strip(),
            database_url=db_url.strip(),
            pool_min_size=_get_int("POSTGRES_POOL_MIN_SIZE", 1),
            pool_max_size=_get_int("POSTGRES_POOL_MAX_SIZE", 10),
            connect_timeout=_get_float("POSTGRES_CONNECT_TIMEOUT", 5.0),
            statement_timeout_ms=_get_int("POSTGRES_STATEMENT_TIMEOUT", 30000),
        )

    def get_conninfo(self) -> str:
        """Return the PostgreSQL connection string / DSN."""
        if self.database_url:
            return self.database_url

        parts = [
            f"host={self.host}",
            f"port={self.port}",
            f"dbname='{self.dbname}'",
            f"user={self.user}",
        ]
        if self.password:
            parts.append(f"password='{self.password}'")
        if self.sslmode:
            parts.append(f"sslmode={self.sslmode}")
        if self.connect_timeout:
            parts.append(f"connect_timeout={int(self.connect_timeout)}")

        # Enforce read-only transaction mode and statement timeout at session level
        session_options = f"-c default_transaction_read_only=on -c statement_timeout={self.statement_timeout_ms}"
        parts.append(f"options='{session_options}'")

        return " ".join(parts)

    def get_safe_conninfo(self) -> str:
        """Return the connection string with credentials masked for safe logging."""
        conninfo = self.get_conninfo()
        if self.password and f"password='{self.password}'" in conninfo:
            return conninfo.replace(f"password='{self.password}'", "password='***'")
        if self.database_url and "@" in self.database_url:
            import re
            return re.sub(r"://([^:]+):([^@]+)@", r"://\1:******@", self.database_url)
        return conninfo

    def __repr__(self) -> str:
        return (
            f"DatabaseConfig(alias='{self.alias}', host='{self.host}', port={self.port}, "
            f"dbname='{self.dbname}', user='{self.user}', password='***', sslmode='{self.sslmode}', "
            f"pool_min={self.pool_min_size}, pool_max={self.pool_max_size})"
        )


def parse_all_database_configs(env_path: Path | str | None = None) -> dict[str, DatabaseConfig]:
    """Parse all database configurations from .env or environment variables.

    Supports both multi-block .env formats and prefixed environment variables.
    """
    configs: dict[str, DatabaseConfig] = {}
    env_file = Path(env_path) if env_path is not None else (Path(__file__).resolve().parent.parent.parent / ".env")

    pool_min = int(os.getenv("POSTGRES_POOL_MIN_SIZE", "1"))
    pool_max = int(os.getenv("POSTGRES_POOL_MAX_SIZE", "10"))
    conn_timeout = float(os.getenv("POSTGRES_CONNECT_TIMEOUT", "5.0"))
    stmt_timeout = int(os.getenv("POSTGRES_STATEMENT_TIMEOUT", "30000"))

    # 1. Parse multi-block .env if file exists
    if env_file.exists():
        try:
            lines = env_file.read_text(encoding="utf-8").splitlines()
            current: dict[str, str] = {}
            for line in lines:
                line_s = line.strip()
                if not line_s or line_s.startswith("#"):
                    if current and "POSTGRES_DB" in current:
                        db_raw = current.get("POSTGRES_DB", "").strip()
                        alias_key = _map_raw_db_to_alias(db_raw)
                        if alias_key:
                            prefix = alias_key.upper()
                            actual_catalog = APPROVED_DATABASE_ALIASES[alias_key]
                            host = current.get("POSTGRES_HOST") or os.getenv(f"{prefix}_DB_HOST") or os.getenv("POSTGRES_HOST") or "106.51.152.194"
                            port = int(current.get("POSTGRES_PORT") or os.getenv(f"{prefix}_DB_PORT") or os.getenv("POSTGRES_PORT") or "8012")
                            user = current.get("POSTGRES_USER") or os.getenv(f"{prefix}_DB_USER") or "mcp_user_p"
                            pwd = current.get("POSTGRES_PASSWORD") or os.getenv(f"{prefix}_DB_PASSWORD") or "k@123"
                            configs[alias_key] = DatabaseConfig(
                                alias=alias_key,
                                host=host.strip(),
                                port=port,
                                dbname=actual_catalog,
                                user=user.strip(),
                                password=pwd.strip(),
                                pool_min_size=pool_min,
                                pool_max_size=pool_max,
                                connect_timeout=conn_timeout,
                                statement_timeout_ms=stmt_timeout,
                            )
                        current = {}
                elif "=" in line_s:
                    k, v = line_s.split("=", 1)
                    k, v = k.strip(), v.strip()
                    if k.startswith("POSTGRES_POOL_") or k.startswith("POSTGRES_CONNECT_") or k.startswith("POSTGRES_STATEMENT_"):
                        pass
                    else:
                        current[k] = v

            if current and "POSTGRES_DB" in current:
                db_raw = current.get("POSTGRES_DB", "").strip()
                alias_key = _map_raw_db_to_alias(db_raw)
                if alias_key:
                    prefix = alias_key.upper()
                    actual_catalog = APPROVED_DATABASE_ALIASES[alias_key]
                    host = current.get("POSTGRES_HOST") or os.getenv(f"{prefix}_DB_HOST") or os.getenv("POSTGRES_HOST") or "106.51.152.194"
                    port = int(current.get("POSTGRES_PORT") or os.getenv(f"{prefix}_DB_PORT") or os.getenv("POSTGRES_PORT") or "8012")
                    user = current.get("POSTGRES_USER") or os.getenv(f"{prefix}_DB_USER") or "mcp_user_p"
                    pwd = current.get("POSTGRES_PASSWORD") or os.getenv(f"{prefix}_DB_PASSWORD") or "k@123"
                    configs[alias_key] = DatabaseConfig(
                        alias=alias_key,
                        host=host.strip(),
                        port=port,
                        dbname=actual_catalog,
                        user=user.strip(),
                        password=pwd.strip(),
                        pool_min_size=pool_min,
                        pool_max_size=pool_max,
                        connect_timeout=conn_timeout,
                        statement_timeout_ms=stmt_timeout,
                    )
        except Exception:
            pass

    # 2. Check for prefixed variables (e.g., FMS_DB_HOST, VMS2_DB_HOST) or fallback to defaults for missing aliases
    for alias_key, actual_catalog in APPROVED_DATABASE_ALIASES.items():
        if alias_key not in configs:
            prefix = alias_key.upper()
            host = os.getenv(f"{prefix}_DB_HOST") or os.getenv("POSTGRES_HOST", "106.51.152.194")
            port = int(os.getenv(f"{prefix}_DB_PORT") or os.getenv("POSTGRES_PORT", "8012"))
            user = os.getenv(f"{prefix}_DB_USER") or os.getenv("POSTGRES_USER", "mcp_user_p")
            pwd = os.getenv(f"{prefix}_DB_PASSWORD") or os.getenv("POSTGRES_PASSWORD", "k@123")
            configs[alias_key] = DatabaseConfig(
                alias=alias_key,
                host=host.strip(),
                port=port,
                dbname=actual_catalog,
                user=user.strip(),
                password=pwd.strip(),
                pool_min_size=pool_min,
                pool_max_size=pool_max,
                connect_timeout=conn_timeout,
                statement_timeout_ms=stmt_timeout,
            )

    return configs


def _map_raw_db_to_alias(raw_name: str) -> str | None:
    """Helper mapping raw DB name to approved alias."""
    norm = raw_name.strip().lower().replace("-", "_").replace(" ", "_")
    if norm in ("fms",):
        return "fms"
    if norm in ("vms2",):
        return "vms2"
    if norm in ("sakthidb", "sakthi_db", "sakthi"):
        return "sakthidb"
    if norm in ("root_tracking", "routetracking", "route_tracking", "root tracking"):
        return "root_tracking"
    if norm in ("pagila",):
        return "pagila"
    return None


def get_database_config(alias: str = "sakthidb") -> DatabaseConfig:
    """Factory returning configured DatabaseConfig instance for specified alias."""
    norm_alias = normalize_database_alias(alias)
    configs = parse_all_database_configs()
    if norm_alias in configs:
        return configs[norm_alias]
    prefix = norm_alias.upper()
    host = os.getenv(f"{prefix}_DB_HOST") or os.getenv("POSTGRES_HOST", "106.51.152.194")
    port = int(os.getenv(f"{prefix}_DB_PORT") or os.getenv("POSTGRES_PORT", "8012"))
    user = os.getenv(f"{prefix}_DB_USER") or os.getenv("POSTGRES_USER", "mcp_user_p")
    pwd = os.getenv(f"{prefix}_DB_PASSWORD") or os.getenv("POSTGRES_PASSWORD", "k@123")
    return DatabaseConfig(
        alias=norm_alias,
        host=host.strip(),
        port=port,
        dbname=APPROVED_DATABASE_ALIASES[norm_alias],
        user=user.strip(),
        password=pwd.strip(),
    )
