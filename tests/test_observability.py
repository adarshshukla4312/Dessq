"""Tests for structured logging secret scrubbing and trace waterfall attribution."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dessq.config import get_settings
from dessq.db.pool import create_app_pool
from dessq.errors import Component, UpstreamProviderError
from dessq.observability.logging import configure_logging, get_logger, scrub_secrets_processor
from dessq.observability.tracing import (
    TraceRepository,
    sql_trace_comment,
    trace_scope,
    trace_span,
)


def test_secret_scrubber_redacts_keys_and_prefixes() -> None:
    payload = {
        "api_key": "should-never-appear",
        "nested": {
            "authorization": "Bearer super-secret-value",
            "note": "called with nace_sk_abcdef1234567890",
            "sarvam": "sk_test123456789",
            "safe_field": "E102",
        },
        "items": [{"token": "xyz987654"}],
    }
    cleaned = scrub_secrets_processor(None, "info", payload)
    rendered = json.dumps(cleaned)
    assert "should-never-appear" not in rendered
    assert "super-secret-value" not in rendered
    assert "abcdef1234567890" not in rendered
    assert "test123456789" not in rendered
    assert "xyz987654" not in rendered
    assert cleaned["nested"]["safe_field"] == "E102"


def test_rotating_jsonl_logger_writes_valid_json(tmp_path: Path) -> None:
    configure_logging(service_name="dessq-test", log_dir=tmp_path, log_filename="test.jsonl")
    log = get_logger("dessq.test")
    log.info("unit_event", api_key="topsecret", employee_id="E102")

    lines = (tmp_path / "test.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) >= 1
    parsed = json.loads(lines[-1])
    assert parsed["event"] == "unit_event"
    assert parsed["api_key"] == "[REDACTED_SECRET]"
    assert parsed["employee_id"] == "E102"


@pytest.mark.asyncio
async def test_trace_waterfall_persists_exact_failure_component() -> None:
    settings = get_settings()
    pool = await create_app_pool(settings.database_url)
    repo = TraceRepository(pool)
    try:
        captured_trace_id: str | None = None
        with pytest.raises(UpstreamProviderError):
            async with trace_scope(channel="eval", query_preview="observability test") as ctx:
                captured_trace_id = ctx.trace_id
                async with trace_span(Component.API_GATEWAY, "handle_request") as root_span:
                    comment = sql_trace_comment()
                    assert ctx.trace_id in comment
                    assert root_span.span_id in comment
                    async with trace_span(Component.RAG_EMBEDDER, "embed_query"):
                        raise UpstreamProviderError(
                            component=Component.RAG_EMBEDDER,
                            error_code="SARVAM_TIMEOUT",
                            message="simulated upstream timeout",
                            upstream_status=504,
                            retryable=True,
                        )
        assert captured_trace_id is not None
        await repo.save_trace(ctx)

        detail = await repo.get_trace_detail(captured_trace_id)
        assert detail is not None
        assert detail["status"] == "error"
        assert detail["failed_component"] == "rag.embedder"
        assert detail["error_code"] == "SARVAM_TIMEOUT"
        assert len(detail["spans"]) == 2
        embed_span = [s for s in detail["spans"] if s["component"] == "rag.embedder"][0]
        assert embed_span["status"] == "error"
        assert embed_span["upstream_status"] == 504
        assert embed_span["parent_span_id"] is not None

        # Cleanup synthetic test trace
        async with pool.connection() as conn:
            await conn.execute("DELETE FROM observability.traces WHERE trace_id = %s", (captured_trace_id,))
    finally:
        await pool.close()


def test_langsmith_bridge_disabled_without_key_and_anonymizes_pii_and_secrets() -> None:
    from pydantic import SecretStr

    from dessq.config import Settings
    from dessq.guardrails.pii_redactor import NeuralPIIRedactor
    from dessq.observability.langsmith_bridge import LangSmithBridge

    settings = Settings(langsmith_tracing=False, langsmith_api_key=SecretStr(""))
    redactor = NeuralPIIRedactor(settings, decision_provider=None)
    bridge = LangSmithBridge(settings, pii_redactor=redactor)

    # Opt-in disabled when LANGSMITH_TRACING=false / key unset
    assert bridge.enabled is False

    raw_tool_trace = {
        "api_key": "ls_secret_should_never_leave",
        "employee": {
            "employee_id": "E102",
            "ticket_id": "DSQ-2026-1002",
            "work_email": "priya.nair@dessq.internal",
            "gov_id_pan": "ABCDE1234F",
            "content": "Contact priya.nair@dessq.internal or +91-98450-11202 for E102.",
        },
        "tool_json": json.dumps(
            {
                "employee_id": "E102",
                "gov_id_pan": "ABCDE1234F",
                "bank_account_last4": "8841",
            }
        ),
    }
    anonymized = bridge.anonymize_payload(raw_tool_trace)
    rendered = json.dumps(anonymized)
    assert "ls_secret_should_never_leave" not in rendered
    assert "priya.nair@dessq.internal" not in rendered
    assert "+91-98450-11202" not in rendered
    assert "ABCDE1234F" not in rendered
    assert "8841" not in rendered
    assert anonymized["employee"]["employee_id"] == "E102"
    assert anonymized["employee"]["ticket_id"] == "DSQ-2026-1002"
    assert anonymized["employee"]["gov_id_pan"] == "[REDACTED_PII_FIELD]"

