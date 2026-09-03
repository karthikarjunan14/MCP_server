"""Enterprise Authorization Engine and Policy Enforcement with Audit Logging."""

import logging
from enum import Enum
from typing import Set

from src.config.database import APPROVED_DATABASE_ALIASES, DatabaseValidationError, normalize_database_alias
from src.utils.logger import AuditEvent, audit_log


class Role(str, Enum):
    """Supported authorization roles."""
    READ_ONLY = "READ_ONLY"


class Permission(str, Enum):
    """Action permission categories."""
    READ = "READ"
    WRITE = "WRITE"
    ADMIN = "ADMIN"


class AuthorizationDeniedError(Exception):
    """Raised when an operation, database, or tool invocation is not authorized."""
    pass


# Map of authorized tools to required permissions
TOOL_PERMISSION_MAP: dict[str, Permission] = {
    "list_schemas": Permission.READ,
    "list_tables": Permission.READ,
    "describe_table": Permission.READ,
    "get_table_data": Permission.READ,
    "get_table_stats": Permission.READ,
    "execute_readonly_query": Permission.READ,
    "list_views": Permission.READ,
    "describe_view": Permission.READ,
}

# Role to granted permission set mapping (Default Deny)
ROLE_PERMISSIONS: dict[Role, Set[Permission]] = {
    Role.READ_ONLY: {Permission.READ},
}


class AuthorizationEngine:
    """Enterprise authorization evaluator enforcing default-deny access control."""

    def __init__(self, default_role: Role = Role.READ_ONLY) -> None:
        self.default_role = default_role

    def is_database_authorized(self, database: str) -> bool:
        """Check whether a database alias is in the approved internal allowlist."""
        try:
            norm = normalize_database_alias(database)
            return norm in APPROVED_DATABASE_ALIASES
        except DatabaseValidationError:
            return False

    def is_tool_authorized(self, tool_name: str, role: Role | None = None) -> bool:
        """Check whether a tool is authorized for the given role."""
        active_role = role or self.default_role
        required_perm = TOOL_PERMISSION_MAP.get(tool_name)
        if required_perm is None:
            return False

        granted_perms = ROLE_PERMISSIONS.get(active_role, set())
        return required_perm in granted_perms

    def authorize_tool_call(
        self,
        tool_name: str,
        database: str,
        role: Role | None = None,
        correlation_id: str | None = None,
    ) -> str:
        """Evaluate authorization for a tool call against a database.

        Args:
            tool_name: Name of tool to execute.
            database: Target database alias.
            role: Active role context (defaults to READ_ONLY).
            correlation_id: Tracing correlation identifier.

        Returns:
            Normalized authorized database alias.

        Raises:
            AuthorizationDeniedError: If operation is not permitted.
        """
        active_role = role or self.default_role

        # 1. Evaluate tool permission
        if not self.is_tool_authorized(tool_name, active_role):
            audit_log(
                AuditEvent.AUTHORIZATION_DENIED,
                level=logging.WARNING,
                correlation_id=correlation_id,
                tool=tool_name,
                database="n/a",
                role=active_role.value,
                reason="unauthorized_tool",
            )
            raise AuthorizationDeniedError(
                f"Authorization denied: Tool '{tool_name}' is not permitted for role '{active_role.value}'."
            )

        # 2. Evaluate database authorization
        try:
            norm_db = normalize_database_alias(database)
        except DatabaseValidationError as exc:
            audit_log(
                AuditEvent.AUTHORIZATION_DENIED,
                level=logging.WARNING,
                correlation_id=correlation_id,
                tool=tool_name,
                database="unauthorized",
                role=active_role.value,
                reason="invalid_or_unauthorized_database",
            )
            raise AuthorizationDeniedError(
                f"Authorization denied: Database '{database}' is not authorized."
            ) from exc

        audit_log(
            AuditEvent.AUTHORIZATION_ALLOWED,
            level=logging.INFO,
            correlation_id=correlation_id,
            tool=tool_name,
            database=norm_db,
            role=active_role.value,
            permission=Permission.READ.value,
        )
        return norm_db


# Singleton authorization engine
authz_engine = AuthorizationEngine()
