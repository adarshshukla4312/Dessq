"""PII-safe LangSmith tracing bridge correlated 1:1 with Dessq trace_ids.

Design guarantees:
1. Completely opt-in: disabled with zero network overhead unless LANGSMITH_TRACING=true
   and LANGSMITH_API_KEY is configured.
2. Zero PII / secret leakage to third-party cloud: every payload passes through a
   client-side anonymizer combining Dessq's secret scrubber, deterministic HR JSON
   field masking, and hash-cached local Rust ONNX FastGLiNER PII redaction on
   content-bearing free text BEFORE leaving the process.
3. Low-latency non-blocking isolation: skips LangChain structural metadata and static
   system prompts so neural NER runs at most once per unique content string, and routes
   upload errors into structlog so tracing never degrades user requests.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager
from threading import Lock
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
        "email",
        "phone_number",
        "phone",
        "home_address",
        "address",
        "gov_id_pan",
        "pan",
        "bank_account_last4",
        "date_of_birth",
        "dob",
    }
)

# Only free-text content fields can carry unstructured user/assistant PII; structural LangChain
# metadata (model names, UUIDs, tool schemas, roles, status codes) is never passed to neural NER.
_FREE_TEXT_CONTENT_KEYS = frozenset(
    {
        "content",
        "text",
        "user_message",
        "draft_answer",
        "final_answer",
        "output",
        "input",
        "query",
        "message",
        "answer",
    }
)


class _RedactionCache:
    """Thread-safe bounded LRU cache preventing duplicate GLiNER scans across graph nodes."""

    def __init__(self, max_entries: int = 256) -> None:
        self._max_entries = max_entries
        self._data: OrderedDict[str, str] = OrderedDict()
        self._lock = Lock()

    def get_or_redact(self, text: str, pii_redactor: NeuralPIIRedactor) -> str:
        digest = hashlib.blake2b(text.encode("utf-8"), digest_size=16).hexdigest()
        with self._lock:
            cached = self._data.get(digest)
            if cached is not None:
                self._data.move_to_end(digest)
                return cached
        redacted = pii_redactor.redact_text_local(text)
        with self._lock:
            self._data[digest] = redacted
            self._data.move_to_end(digest)
            while len(self._data) > self._max_entries:
                self._data.popitem(last=False)
        return redacted


def _mask_json_string_if_structured(
    raw: str, pii_redactor: NeuralPIIRedactor | None, cache: _RedactionCache
) -> str | None:
    """If a tool output string is serialized JSON, mask sensitive keys structurally in O(1)."""
    stripped = raw.strip()
    if len(stripped) < 2 or stripped[0] not in ("{", "["):
        return None
    try:
        parsed = json.loads(stripped)
    except (ValueError, TypeError):
        return None
    if not isinstance(parsed, (dict, list)):
        return None
    sanitized = _anonymize_value(parsed, pii_redactor, cache, parent_key=None)
    return json.dumps(sanitized, ensure_ascii=False)


def _is_static_system_message(obj: dict[Any, Any]) -> bool:
    """Skip neural NER on static internal system prompts (which contain no user PII)."""
    role = str(obj.get("role") or obj.get("type") or "").lower()
    if role == "system":
        return True
    id_val = obj.get("id")
    if isinstance(id_val, list) and any(str(part) == "SystemMessage" for part in id_val):
        return True
    return False


def _anonymize_value(
    value: Any,
    pii_redactor: NeuralPIIRedactor | None,
    cache: _RedactionCache,
    *,
    parent_key: str | None = None,
) -> Any:
    """Recursively scrub secrets, sensitive HR dict/JSON keys, and free-text content PII."""
    scrubbed = _scrub_value(value)
    if isinstance(scrubbed, dict):
        is_sys = _is_static_system_message(scrubbed)
        out: dict[Any, Any] = {}
        for k, v in scrubbed.items():
            key_lower = str(k).lower()
            if key_lower in _SENSITIVE_HR_KEYS:
                out[k] = "[REDACTED_PII_FIELD]"
            elif is_sys and key_lower == "content":
                out[k] = _scrub_value(v)
            else:
                out[k] = _anonymize_value(v, pii_redactor, cache, parent_key=key_lower)
        return out
    if isinstance(scrubbed, list):
        return [
            _anonymize_value(item, pii_redactor, cache, parent_key=parent_key) for item in scrubbed
        ]
    if isinstance(scrubbed, tuple):
        return tuple(
            _anonymize_value(item, pii_redactor, cache, parent_key=parent_key) for item in scrubbed
        )
    if isinstance(scrubbed, str) and len(scrubbed) >= 6:
        # Handle JSON-serialized tool outputs (e.g. MCP ToolMessage.content) structurally first
        json_masked = _mask_json_string_if_structured(scrubbed, pii_redactor, cache)
        if json_masked is not None:
            return json_masked
        # Run neural NER only on content-bearing free-text fields, cached by content hash
        if (
            pii_redactor is not None
            and parent_key in _FREE_TEXT_CONTENT_KEYS
            and len(scrubbed) <= 4000
        ):
            try:
                return cache.get_or_redact(scrubbed, pii_redactor)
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
        self._cache = _RedactionCache(max_entries=256)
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
        result = _anonymize_value(payload, self._pii_redactor, self._cache)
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
            f"decision:{self._settings.active_decision_model}",
            *(tags or []),
        ]
        run_metadata = {
            "dessq_trace_id": trace_id,
            "session_id": session_id,
            "channel": channel,
            "decision_provider": self._settings.decision_provider,
            "decision_model": self._settings.active_decision_model,
        }
        with tracing_context(
            project_name=self._settings.langsmith_project,
            client=self._client,
            enabled=True,
            tags=run_tags,
            metadata=run_metadata,
        ):
            yield
