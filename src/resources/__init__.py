"""MCP Resource definitions and handlers."""

from src.resources.postgres import register_postgres_resources

__all__ = ["register_postgres_resources"]
