"""MCP Application Entry Point with Structured Logging and Lifecycle Management."""

import sys
import logging
from contextlib import asynccontextmanager
from pathlib import Path

# Ensure project root is in sys.path when executed directly
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

# On Windows, configure selector event loop policy for async psycopg socket support
if sys.platform == "win32":
    import asyncio
    try:
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    except Exception:
        pass

from mcp.server.mcpserver import MCPServer
from src.config.server import ServerConfig
from src.tools import register_postgres_tools
from src.resources import register_postgres_resources
from src.prompts import register_postgres_prompts
from src.services.postgres import postgres_service
from src.utils.logger import AuditEvent, audit_log, logger


@asynccontextmanager
async def app_lifespan(server: MCPServer):
    """Manage application lifecycle, database connection pool, and graceful teardown."""
    audit_log(AuditEvent.SERVER_START, level=logging.INFO, server_name=server.name, version=server.version)
    try:
        await postgres_service.connect()
    except Exception as exc:
        audit_log(
            AuditEvent.DATABASE_FAILURE,
            level=logging.WARNING,
            status="startup_unconnected",
            error_type=type(exc).__name__,
        )
    try:
        yield
    finally:
        await postgres_service.disconnect()
        audit_log(AuditEvent.SERVER_STOP, level=logging.INFO, server_name=server.name)


# Initialize MCP server instance with lifespan
mcp = MCPServer(
    name="company-mcp-server",
    instructions="Production MCP server for enterprise operations.",
    version="0.1.0",
    lifespan=app_lifespan,
)

# Register capabilities
register_postgres_tools(mcp)
register_postgres_resources(mcp)
register_postgres_prompts(mcp)


def parse_server_config() -> ServerConfig:
    """Parse server configuration from environment and optional command-line flags."""
    import argparse

    env_cfg = ServerConfig.from_env()

    parser = argparse.ArgumentParser(description="Company MCP Server", add_help=False)
    parser.add_argument("--transport", choices=["stdio", "streamable-http", "streamable_http", "http"], default=None)
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--path", default=None)

    args, _ = parser.parse_known_args()

    transport = env_cfg.transport
    if args.transport:
        norm = args.transport.lower().replace("_", "-")
        transport = "streamable-http" if norm in ("http", "streamable-http", "streamable") else "stdio"

    host = args.host.strip() if args.host else env_cfg.host
    port = args.port if args.port is not None else env_cfg.port
    path = args.path.strip() if args.path else env_cfg.streamable_http_path
    if not path.startswith("/"):
        path = f"/{path}"

    return ServerConfig(
        transport=transport,
        host=host,
        port=port,
        streamable_http_path=path,
        name=env_cfg.name,
        version=env_cfg.version,
    )


def main() -> None:
    """Run the MCP server over the configured transport (stdio or streamable-http)."""
    cfg = parse_server_config()

    if cfg.transport == "streamable-http":
        audit_log(
            AuditEvent.SERVER_START,
            level=logging.INFO,
            transport="streamable-http",
            host=cfg.host,
            port=cfg.port,
            path=cfg.streamable_http_path,
        )
        mcp.run(
            transport="streamable-http",
            host=cfg.host,
            port=cfg.port,
            streamable_http_path=cfg.streamable_http_path,
        )
    else:
        audit_log(
            AuditEvent.SERVER_START,
            level=logging.INFO,
            transport="stdio",
        )
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()

