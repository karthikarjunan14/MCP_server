"""Enterprise Structured Logging and Audit Subsystem for MCP Server.

Ensures:
1. Strict stderr-only output (never pollutes stdout which is reserved for MCP JSON-RPC).
2. Automated secret redaction (passwords, tokens, DSNs, private connection parameters).
3. Consistent structured event format with correlation IDs.
4. Zero logging of raw database records or full user queries.
"""

import os
import re
import sys
import time
import uuid
import logging
from enum import Enum
from typing import Any

# Regex patterns for sensitive data redaction
SENSITIVE_PATTERNS = [
    (re.compile(r'(password|passwd|secret|token|api_key)\s*[:=]\s*[\'"][^\'"]+[\'"]', re.IGNORECASE), r'\1=***'),
    (re.compile(r'(postgres(?:ql)?://)([^:@/]+):([^@/]+)@', re.IGNORECASE), r'\1\2:***@'),
    (re.compile(r'password=[^\s]+', re.IGNORECASE), 'password=***'),
]


class AuditEvent(str, Enum):
    """Canonical audit event categories."""
    SERVER_START = "SERVER_START"
    SERVER_STOP = "SERVER_STOP"
    DATABASE_CONNECT = "DATABASE_CONNECT"
    DATABASE_DISCONNECT = "DATABASE_DISCONNECT"
    DATABASE_FAILURE = "DATABASE_FAILURE"
    AUTHORIZATION_ALLOWED = "AUTHORIZATION_ALLOWED"
    AUTHORIZATION_DENIED = "AUTHORIZATION_DENIED"
    TOOL_START = "TOOL_START"
    TOOL_SUCCESS = "TOOL_SUCCESS"
    TOOL_FAILURE = "TOOL_FAILURE"
    READONLY_QUERY_ALLOWED = "READONLY_QUERY_ALLOWED"
    READONLY_QUERY_REJECTED = "READONLY_QUERY_REJECTED"
    SECURITY_VALIDATION_FAILURE = "SECURITY_VALIDATION_FAILURE"


class RedactingFormatter(logging.Formatter):
    """Logging formatter that scrubs secrets and outputs structured key-value pairs."""

    def format(self, record: logging.LogRecord) -> str:
        orig_msg = super().format(record)
        redacted = orig_msg
        for pattern, replacement in SENSITIVE_PATTERNS:
            redacted = pattern.sub(replacement, redacted)
        return redacted


def get_logger(name: str = "mcp_server") -> logging.Logger:
    """Retrieve or configure the structured application logger targeting stderr."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        level_name = os.getenv("LOG_LEVEL", "INFO").upper()
        level = getattr(logging, level_name, logging.INFO)
        logger.setLevel(level)

        handler = logging.StreamHandler(sys.stderr)
        handler.setLevel(level)
        formatter = RedactingFormatter(
            fmt="%(asctime)s [%(levelname)s] %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%SZ",
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        logger.propagate = False
    return logger


logger = get_logger("mcp_server")


def generate_correlation_id() -> str:
    """Generate a compact, safe correlation identifier for tracing."""
    return uuid.uuid4().hex[:8]


def audit_log(
    event: AuditEvent,
    level: int = logging.INFO,
    correlation_id: str | None = None,
    **kwargs: Any,
) -> None:
    """Emit a structured audit log event to stderr.

    Args:
        event: Canonical AuditEvent enum value.
        level: Logging level (e.g. logging.INFO, logging.WARNING, logging.ERROR).
        correlation_id: Tracing identifier.
        **kwargs: Structured audit attributes (tool, database, status, duration_ms, error_type).
    """
    corr_id = correlation_id or generate_correlation_id()
    fields = [f"event={event.value}", f"request_id={corr_id}"]

    for key, val in kwargs.items():
        if val is not None:
            # Mask or sanitize values
            str_val = str(val).replace("\n", " ").replace("\r", "")
            for pattern, replacement in SENSITIVE_PATTERNS:
                str_val = pattern.sub(replacement, str_val)
            fields.append(f"{key}={str_val}")

    msg = " ".join(fields)
    logger.log(level, msg)
