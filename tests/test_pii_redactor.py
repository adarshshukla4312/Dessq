"""Tests for zero-regex FastGLiNER Rust ONNX PII redaction + Drex audit."""

from __future__ import annotations

import pytest

from dessq.config import get_settings
from dessq.decisions.factory import create_decision_provider
from dessq.guardrails.pii_redactor import NeuralPIIRedactor


@pytest.mark.asyncio
async def test_gliner_redacts_indian_and_global_pii_while_preserving_operational_ids() -> None:
    settings = get_settings()
    decision = create_decision_provider(settings)
    redactor = NeuralPIIRedactor(settings, decision_provider=decision)

    sample = (
        "Employee E102 (Priya Nair, Platform Engineering) has ticket DSQ-2026-1002 and asset AST-4002. "
        "Work email: priya.nair@dessq.internal, personal email: priya.nair92@example.org. "
        "Phone: +91-98450-11202. Home address: 42 100ft Road, Indiranagar, Bengaluru 560038. "
        "PAN: ABCDE1234F. Bank account ending in 8841. Policy ref HR-001 §2.2."
    )
    result = await redactor.redact_and_audit(sample, user_query="Show employee E102 profile")

    # All sensitive values must be completely absent
    for secret_pii in (
        "priya.nair@dessq.internal",
        "priya.nair92@example.org",
        "+91-98450-11202",
        "42 100ft Road, Indiranagar, Bengaluru 560038",
        "ABCDE1234F",
        "8841",
    ):
        assert secret_pii not in result.text, f"PII leaked: {secret_pii} in {result.text}"

    # Operational IDs must remain intact
    for op_id in ("E102", "DSQ-2026-1002", "AST-4002", "HR-001"):
        assert op_id in result.text, f"Operational ID lost: {op_id} in {result.text}"

    assert result.audit_passed, f"Drex audit failed: pii={result.pii_audit_probability}, leak={result.leak_audit_probability}"
    assert "[REDACTED_" in result.text
