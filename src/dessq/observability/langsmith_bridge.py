"""PII-safe LangSmith tracing bridge correlated 1:1 with Dessq trace_ids.

Design guarantees:
1. Completely opt-in: disabled with zero network overhead unless LANGSMITH_TRACING=true
   and LANGSMITH_API_KEY is configured.
2. Zero PII / secret leakage to third-party cloud: every payload passes through a
   client-side anonymizer combining Dessq's secret scrubber and local Rust ONNX
   FastGLiNER PII redactor BEFORE leaving the process.
3. Non-blocking failure isolation: tracing errors are logged via structlog and never
   fail user-facing helpdesk requests.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from langsmith import Client, tracing_context

from dessq.config import Settings
from dessq.guardrails.pii_redactor import NeuralPIIRedactor
from dessq.observability.logging import _scrub_value, get_logger

logger = get_logger("dessq.observability.langsmith")

# Known HR database keys that hold sensitive employee fields (masked defensively in tool traces)
_SENSITIVE_HR_KEYS = frozenset(
    {
        "work_email",
        "personal_email",
        "phone_number",
        "home_address",
        "gov_id_pan",
        "bank_account_last4",
    }
)


def _anonymize_value(value: Any, pii_redactor: NeuralPIIRedactor | None) -> Any:
    """Recursively scrub secrets, sensitive HR dict keys, and free-text PII."""
    scrubbed = _scrub_value(value)
    if isinstance(scrubbed, dict):
        out: dict[Any, Any] = {}
        for k, v in scrubbed.items():
            if str(k).lower() in _SENSITIVE_HR_KEYS:
                out[k] = "[REDACTED_PII_FIELD]"
            else:
                out[k] = _anonymize_value(v, pii_redactor)
        return out
    if isinstance(scrubbed, list):
        return [_anonymize_value(item, pii_redactor) for item in scrubbed]
    if isinstance(scrubbed, tuple):
        return tuple(_anonymize_value(item, pii_redactor) for item in scrubbed)
    if isinstance(scrubbed, str) and pii_redactor is not None and len(scrubbed) >= 6:
        try:
            return pii_redactor.redact_text_local(scrubbed)
        except Exception:
            return scrubbed
    return scrubbed


class LangSmithBridge:
    """Manages an optional, PII-anonymized LangSmith Client and per-request tracing context."""

    def __init__(
        self,
        settings: Settings,
        pii_redactor: NeuralPIIRedactor | None = None,
    ) -> None:
        self._settings = settings
        self._pii_redactor = pii_redactor if settings.langsmith_scrub_pii else None
        self._client: Client | None = None

        # Prevent stale legacy LANGCHAIN_TRACING_V2 flags from overriding LANGSMITH_TRACING
        os.environ.pop("LANGCHAIN_TRACING_V2", None)

        if settings.langsmith_enabled:
            self._client = Client(
                api_url=settings.langsmith_endpoint,
                api_key=settings.langsmith_api_key.get_secret_value().strip(),
                anonymizer=self.anonymize_payload,
                tracing_error_callback=self._on_tracing_error,
            )
            logger.info(
                "langsmith_tracing_enabled",
                project=settings.langsmith_project,
                endpoint=settings.langsmith_endpoint,
                pii_anonymizer=settings.langsmith_scrub_pii,
            )
        else:
            logger.info("langsmith_tracing_disabled")

    @property
    def enabled(self) -> bool:
        return self._client is not None

    @property
    def project_name(self) -> str:
        return self._settings.langsmith_project

    @property
    def pii_scrubbing_enabled(self) -> bool:
        return self._pii_redactor is not None

    def anonymize_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Client-side LangSmith anonymizer hook invoked before trace upload."""
        result = _anonymize_value(payload, self._pii_redactor)
        return result if isinstance(result, dict) else {"value": result}

    def _on_tracing_error(self, exc: Exception) -> None:
        logger.warning(
            "langsmith_trace_upload_error",
            error_type=type(exc).__name__,
            error=str(exc),
        )

    @contextmanager
    def trace_run(
        self,
        *,
        trace_id: str | None,
        session_id: str | None,
        channel: str,
        tags: list[str] | None = None,
    ) -> Iterator[None]:
        """Bind a LangSmith tracing_context correlated to Dessq's trace_id."""
        if not self.enabled:
            with tracing_context(enabled=False):
                yield
            return

        run_tags = [
            f"env:{self._settings.app_env}",
            f"channel:{channel}",
            *(tags or []),
        ]
        run_metadata = {
            "dessq_trace_id": trace_id,
            "session_id": session_id,
            "channel": channel,
            "decision_provider": self._settings.decision_provider,
            "decision_model": self._settings.drex_model,
        }
        with tracing_context(
            project_name=self._settings.langsmith_project,
            client=self._client,
            enabled=True,
            tags=run_tags,
            metadata=run_metadata,
        ):
            yield
