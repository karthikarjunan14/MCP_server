"""MCP Server and Transport Configuration."""

import os
from dataclasses import dataclass
from typing import Literal

TransportType = Literal["stdio", "streamable-http"]


@dataclass(frozen=True)
class ServerConfig:
    """Server transport and network binding configuration."""

    transport: TransportType = "stdio"
    host: str = "0.0.0.0"
    port: int = 8000
    streamable_http_path: str = "/mcp"
    name: str = "company-mcp-server"
    version: str = "0.1.0"

    @classmethod
    def from_env(cls) -> "ServerConfig":
        """Load ServerConfig from active environment variables or defaults."""
        raw_transport = os.getenv("MCP_TRANSPORT") or os.getenv("TRANSPORT") or "stdio"
        norm_transport = raw_transport.strip().lower().replace("_", "-")
        if norm_transport in ("http", "streamable_http", "streamable-http", "streamable"):
            transport: TransportType = "streamable-http"
        else:
            transport = "stdio"

        raw_host = os.getenv("MCP_HOST") or os.getenv("HOST") or "0.0.0.0"
        raw_port = os.getenv("MCP_PORT") or os.getenv("PORT") or "8000"
        try:
            port = int(raw_port.strip())
        except ValueError:
            port = 8000

        raw_path = os.getenv("MCP_PATH") or os.getenv("MCP_ENDPOINT") or "/mcp"
        path = raw_path.strip()
        if not path.startswith("/"):
            path = f"/{path}"

        return cls(
            transport=transport,
            host=raw_host.strip(),
            port=port,
            streamable_http_path=path,
        )
