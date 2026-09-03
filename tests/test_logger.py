"""Automated unit tests for Step 20 Structured Logging and Auditing Subsystem."""

import io
import sys
import logging
import unittest
from unittest.mock import patch

from src.utils.logger import (
    AuditEvent,
    RedactingFormatter,
    audit_log,
    generate_correlation_id,
    get_logger,
)


class TestLoggingAndAuditing(unittest.TestCase):
    """Validate structured logging, secret redaction, audit categories, and stderr routing."""

    def setUp(self) -> None:
        self.log_stream = io.StringIO()
        self.handler = logging.StreamHandler(self.log_stream)
        self.handler.setFormatter(RedactingFormatter(fmt="%(levelname)s %(message)s"))
        self.logger = logging.getLogger("test_audit_logger")
        self.logger.handlers.clear()
        self.logger.addHandler(self.handler)
        self.logger.setLevel(logging.DEBUG)

    # 1. Secret Redaction Tests
    def test_01_password_redaction(self) -> None:
        raw_msg = "event=database_connect password='SuperSecretPassword123' db=sakthidb"
        record = logging.LogRecord("test", logging.INFO, "path", 1, raw_msg, (), None)
        formatted = self.handler.format(record)
        self.assertNotIn("SuperSecretPassword123", formatted)
        self.assertIn("password=***", formatted)

    def test_02_dsn_redaction(self) -> None:
        raw_msg = "Connecting to postgresql://mcp_user_p:SuperSecret123@106.51.152.194:8012/sakthi_db"
        record = logging.LogRecord("test", logging.INFO, "path", 1, raw_msg, (), None)
        formatted = self.handler.format(record)
        self.assertNotIn("SuperSecret123", formatted)
        self.assertIn("postgresql://mcp_user_p:***@", formatted)

    # 2. Correlation ID Generation
    def test_03_correlation_id_format(self) -> None:
        cid = generate_correlation_id()
        self.assertIsInstance(cid, str)
        self.assertEqual(len(cid), 8)

    # 3. Structured Audit Events
    def test_04_audit_log_structure(self) -> None:
        with patch("src.utils.logger.logger", self.logger):
            audit_log(
                AuditEvent.TOOL_SUCCESS,
                level=logging.INFO,
                correlation_id="test1234",
                tool="list_schemas",
                database="sakthidb",
                duration_ms=15.4,
                status="success",
            )
        output = self.log_stream.getvalue()
        self.assertIn("event=TOOL_SUCCESS", output)
        self.assertIn("request_id=test1234", output)
        self.assertIn("tool=list_schemas", output)
        self.assertIn("database=sakthidb", output)
        self.assertIn("duration_ms=15.4", output)

    def test_05_authorization_denied_audit(self) -> None:
        with patch("src.utils.logger.logger", self.logger):
            audit_log(
                AuditEvent.AUTHORIZATION_DENIED,
                level=logging.WARNING,
                correlation_id="authz999",
                tool="execute_readonly_query",
                database="unauthorized",
                reason="invalid_database",
            )
        output = self.log_stream.getvalue()
        self.assertIn("event=AUTHORIZATION_DENIED", output)
        self.assertIn("request_id=authz999", output)
        self.assertIn("reason=invalid_database", output)

    def test_06_database_lifecycle_audit(self) -> None:
        with patch("src.utils.logger.logger", self.logger):
            audit_log(
                AuditEvent.DATABASE_CONNECT,
                level=logging.INFO,
                database="pagila",
                status="connected",
            )
            audit_log(
                AuditEvent.DATABASE_DISCONNECT,
                level=logging.INFO,
                status="all_pools_closed",
            )
        output = self.log_stream.getvalue()
        self.assertIn("event=DATABASE_CONNECT", output)
        self.assertIn("database=pagila", output)
        self.assertIn("event=DATABASE_DISCONNECT", output)

    def test_07_readonly_query_audit_omits_raw_sql_and_rows(self) -> None:
        with patch("src.utils.logger.logger", self.logger):
            audit_log(
                AuditEvent.READONLY_QUERY_ALLOWED,
                level=logging.INFO,
                database="fms",
                category="SELECT",
                limit=100,
                row_count=42,
            )
        output = self.log_stream.getvalue()
        self.assertIn("event=READONLY_QUERY_ALLOWED", output)
        self.assertIn("database=fms", output)
        self.assertIn("category=SELECT", output)
        self.assertIn("row_count=42", output)
        # Verify no SQL query literals or row contents are logged
        self.assertNotIn("SELECT * FROM sensitive_table", output)

    def test_08_stderr_target(self) -> None:
        """Verify default logger handler targets sys.stderr."""
        log = get_logger("mcp_server")
        self.assertTrue(any(isinstance(h, logging.StreamHandler) and h.stream is sys.stderr for h in log.handlers))


if __name__ == "__main__":
    unittest.main()
