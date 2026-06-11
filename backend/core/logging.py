"""Structured logging configuration for AlphaForge.

Provides JSON-formatted logs with consistent fields:
- timestamp
- level
- logger
- message
- module
- function
- line
- extra (request_id, user, etc.)
"""

# Thread-local storage for request ID
import contextvars
import json
import logging
import sys
import uuid
from datetime import UTC, datetime

request_id_ctx = contextvars.ContextVar("request_id", default="")


def get_request_id() -> str:
    """Get the current request ID."""
    return request_id_ctx.get() or "no-request"


def set_request_id(rid: str) -> str:
    """Set the request ID and return the token for reset."""
    return request_id_ctx.set(rid)


def generate_request_id() -> str:
    """Generate a new request ID."""
    rid = uuid.uuid4().hex[:12]
    request_id_ctx.set(rid)
    return rid


class RequestIDFilter(logging.Filter):
    """Logging filter that injects request_id into every log record."""

    def filter(self, record):
        record.request_id = request_id_ctx.get() or "no-request"
        return True


class StructuredFormatter(logging.Formatter):
    """JSON structured log formatter."""

    def format(self, record):
        log_entry = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
        }

        # Add exception info if present
        if record.exc_info and record.exc_info[0]:
            log_entry["exception"] = self.formatException(record.exc_info)

        # Add request context if available
        if hasattr(record, "request_id"):
            log_entry["request_id"] = record.request_id
        if hasattr(record, "user"):
            log_entry["user"] = record.user

        return json.dumps(log_entry)


def setup_structured_logging(level: str = "INFO", json_format: bool = False):
    """Configure structured logging for the application.

    Args:
        level: Log level (DEBUG, INFO, WARNING, ERROR)
        json_format: If True, use JSON format; otherwise use readable text
    """
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, level.upper(), logging.INFO))

    # Remove existing handlers
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)

    if json_format:
        formatter = StructuredFormatter()
    else:
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )

    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(RequestIDFilter())
    handler.setFormatter(formatter)
    root_logger.addHandler(handler)

    logging.getLogger("uvicorn").setLevel(logging.WARNING)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)

    return root_logger
