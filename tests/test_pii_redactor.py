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


@pytest.mark.asyncio
async def test_gliner_multibyte_unicode_offsets_do_not_drift() -> None:
    settings = get_settings()
    redactor = NeuralPIIRedactor(settings, decision_provider=None)
    sample = "Per [IT-001 §1.1] — pay ₹25,000, email priya.nair@dessq.internal, phone +91-98450-11202."
    result = await redactor.redact_and_audit(sample)
    assert "priya" not in result.text
    assert "dessq.internal" not in result.text
    assert "+91" not in result.text
    assert "98450" not in result.text
    assert "[REDACTED_EMAIL]" in result.text
    assert "[REDACTED_PHONE]" in result.text
    assert "₹25,000" in result.text
    assert "[IT-001 §1.1]" in result.text


@pytest.mark.asyncio
async def test_yubikey_hardware_token_not_falsely_redacted() -> None:
    settings = get_settings()
    redactor = NeuralPIIRedactor(settings, decision_provider=None)
    sample = "Employees must enroll a FIDO2 hardware security key (YubiKey 5C NFC) [IT-001 §1.1]."
    result = await redactor.redact_and_audit(sample)
    assert "YubiKey 5C NFC" in result.text
    assert len(result.redactions) == 0

