"""Structured JSON logging to stdout and rotating JSONL files with secret scrubbing."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

import structlog

_SECRET_KEY_EXACT_OR_SUFFIX = (
    "api_key",
    "apikey",
    "authorization",
    "auth_token",
    "access_token",
    "refresh_token",
    "id_token",
    "bearer_token",
    "token",
    "password",
    "passwd",
    "secret",
    "cookie",
    "credential",
    "credentials",
    "subscription-key",
    "subscription_key",
)

_SAFE_TOKEN_METRIC_KEYS = frozenset(
    {
        "prompt_tokens",
        "completion_tokens",
        "input_tokens",
        "output_tokens",
        "total_tokens",
        "cached_tokens",
        "token_count",
        "max_tokens",
    }
)

_SECRET_VALUE_PREFIXES = (
    "nace_sk_",
    "sk_",
    "Bearer ",
    "Token ",
)


def _is_secret_key(key_lower: str) -> bool:
    if key_lower in _SAFE_TOKEN_METRIC_KEYS:
        return False
    return any(tok in key_lower for tok in _SECRET_KEY_EXACT_OR_SUFFIX)


def _scrub_value(value: Any) -> Any:
    """Recursively redact sensitive keys and known credential prefixes."""
    if isinstance(value, dict):
        cleaned: dict[Any, Any] = {}
        for k, v in value.items():
            key_lower = str(k).lower()
            if _is_secret_key(key_lower):
                cleaned[k] = "[REDACTED_SECRET]"
            else:
                cleaned[k] = _scrub_value(v)
        return cleaned
    if isinstance(value, list):
        return [_scrub_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_scrub_value(item) for item in value)
    if isinstance(value, str):
        for prefix in _SECRET_VALUE_PREFIXES:
            if value.startswith(prefix) and len(value) > len(prefix) + 4:
                return f"{prefix}[REDACTED]"
            if prefix in value and prefix in ("nace_sk_", "sk_"):
                idx = value.find(prefix)
                return value[:idx] + f"{prefix}[REDACTED]"
    return value


def scrub_secrets_processor(
    _logger: Any, _method_name: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    """Structlog processor ensuring secrets never enter stdout or JSONL logs."""
    return _scrub_value(event_dict)


def configure_logging(
    *,
    service_name: str,
    log_level: str = "INFO",
    log_dir: Path | str = Path("./logs"),
    log_filename: str = "backend.jsonl",
) -> None:
    """Configure structlog and stdlib logging with JSON stdout + rotating JSONL output."""
    target_dir = Path(log_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    log_path = target_dir / log_filename

    level = getattr(logging, log_level.upper(), logging.INFO)

    shared_processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        scrub_secrets_processor,
    ]

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared_processors,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.JSONRenderer(),
        ],
    )

    stdout_handler = logging.StreamHandler(sys.stdout)
    stdout_handler.setFormatter(formatter)
    stdout_handler.setLevel(level)

    file_handler = RotatingFileHandler(
        log_path,
        maxBytes=10 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(level)

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.setLevel(level)
    root_logger.addHandler(stdout_handler)
    root_logger.addHandler(file_handler)

    # Quiet noisy transport loggers while retaining errors
    for noisy in ("httpx", "httpcore", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(service=service_name)


def get_logger(name: str = "dessq") -> structlog.stdlib.BoundLogger:
    """Return a structured logger bound to name."""
    return structlog.get_logger(name)
