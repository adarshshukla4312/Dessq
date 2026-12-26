"""Zero-regex PII redactor: local Rust ONNX GLiNER-PII + Drex audit & semantic Locate escalation."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from fast_gliner import FastGLiNER

from dessq.config import Settings
from dessq.decisions.base import DecisionProvider, NoulQuestion
from dessq.errors import Component, UpstreamProviderError
from dessq.observability.logging import get_logger
from dessq.observability.tracing import trace_span

logger = get_logger("dessq.pii")

# Curated non-overlapping label set to avoid GLiNER attention dilution.
_PII_LABELS: list[str] = [
    "email",
    "phone number",
    "address",
    "tax identification number",
    "PAN number",
    "Aadhaar number",
    "bank account number",
    "date of birth",
    "password",
]

_LABEL_TO_TOKEN: dict[str, str] = {
    "email": "[REDACTED_EMAIL]",
    "phone number": "[REDACTED_PHONE]",
    "address": "[REDACTED_ADDRESS]",
    "tax identification number": "[REDACTED_GOV_ID]",
    "PAN number": "[REDACTED_GOV_ID]",
    "Aadhaar number": "[REDACTED_GOV_ID]",
    "bank account number": "[REDACTED_FINANCIAL]",
    "date of birth": "[REDACTED_DOB]",
    "password": "[REDACTED_SECRET]",
}

# Operational identifiers preserved without regex (strict structural prefix checks).
_PRESERVED_PREFIXES = ("DSQ-2026-", "AST-", "HR-00", "IT-00", "SN-DSQ-")


_LABEL_THRESHOLDS: dict[str, float] = {
    # Prevent security hardware product names (e.g. YubiKey) from tripping the password label
    "password": 0.72,
}


def _utf8_byte_span_to_char_span(
    segment: str, raw_start: int, raw_end: int, ent_text: str
) -> tuple[int, int]:
    """Convert Rust gline-rs UTF-8 byte offsets into exact Python str character indices."""
    seg_bytes = segment.encode("utf-8")
    if 0 <= raw_start <= raw_end <= len(seg_bytes):
        char_start = len(seg_bytes[:raw_start].decode("utf-8", errors="ignore"))
        char_end = len(seg_bytes[:raw_end].decode("utf-8", errors="ignore"))
        if segment[char_start:char_end] == ent_text:
            return char_start, char_end
    # Fallback if a runtime backend already returns Unicode code-point indices
    if 0 <= raw_start <= raw_end <= len(segment) and segment[raw_start:raw_end] == ent_text:
        return raw_start, raw_end
    found = segment.find(ent_text)
    if found != -1:
        return found, found + len(ent_text)
    return raw_start, raw_end


def _is_operational_identifier(span_text: str) -> bool:
    """Return True for non-PII internal operational IDs (E102, DSQ-2026-1001, AST-4002, HR-001)."""
    clean = span_text.strip().strip(".,:;()[]")
    if not clean:
        return False
    if clean.startswith("[REDACTED_") or clean.startswith("REDACTED_"):
        return True
    if any(clean.startswith(prefix) for prefix in _PRESERVED_PREFIXES):
        return True
    if 3 <= len(clean) <= 5 and clean[0] == "E" and clean[1:].isdigit():
        return True
    return False


def _overlaps_existing_placeholder(text: str, start: int, end: int) -> bool:
    """Prevent re-redacting characters inside already-inserted [REDACTED_*] tokens."""
    left = text.rfind("[REDACTED_", 0, end)
    if left != -1:
        right = text.find("]", left)
        if right != -1 and start <= right:
            return True
    return False


@dataclass(frozen=True)
class PIIRedactionResult:
    text: str
    redactions: list[dict[str, Any]]
    audit_passed: bool
    leaked_instructions: bool
    pii_audit_probability: float
    leak_audit_probability: float
    passes_run: int
    blocked_output: bool = False


class NeuralPIIRedactor:
    """Zero-regex output sanitizer: FastGLiNER ONNX -> Drex audit -> Drex Locate escalation."""

    def __init__(self, settings: Settings, decision_provider: DecisionProvider | None = None) -> None:
        self._settings = settings
        self._decision_provider = decision_provider
        self._model: FastGLiNER | None = None
        self._load_lock = asyncio.Lock()

    def _load_sync(self) -> FastGLiNER:
        if self._model is not None:
            return self._model
        onnx_file = self._settings.pii_gliner_onnx_file
        allow_patterns = [
            "gliner_config.json",
            "config.json",
            "tokenizer.json",
            "tokenizer_config.json",
            "special_tokens_map.json",
            "added_tokens.json",
            onnx_file,
        ]
        model = FastGLiNER.from_pretrained(
            self._settings.pii_gliner_model,
            onnx_path=onnx_file,
            execution_provider="cpu",
            allow_patterns=allow_patterns,
        )
        self._model = model
        logger.info(
            "gliner_pii_loaded",
            component=Component.GUARDRAIL_OUTPUT_PII_NER.value,
            model=self._settings.pii_gliner_model,
            onnx_file=onnx_file,
        )
        return model

    async def warmup(self) -> None:
        async with self._load_lock:
            await asyncio.to_thread(self._load_sync)

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def _split_segments(self, text: str, *, max_chars: int = 900) -> list[tuple[int, str]]:
        """Keep every segment within mDeBERTa's 384-token window."""
        if len(text) <= max_chars:
            return [(0, text)]
        segments: list[tuple[int, str]] = []
        start = 0
        length = len(text)
        while start < length:
            end = min(start + max_chars, length)
            if end < length:
                newline_pos = text.rfind("\n", start, end)
                space_pos = text.rfind(" ", start, end)
                cut = newline_pos if newline_pos > start + 200 else space_pos
                if cut > start:
                    end = cut
            segments.append((start, text[start:end]))
            start = end
        return segments

    def _merge_spans(self, spans: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not spans:
            return []
        ordered = sorted(spans, key=lambda s: (s["start"], -(s["end"] - s["start"])))
        merged: list[dict[str, Any]] = [ordered[0]]
        for cur in ordered[1:]:
            prev = merged[-1]
            if cur["start"] < prev["end"]:
                if cur["score"] > prev["score"]:
                    merged[-1] = {
                        "start": min(prev["start"], cur["start"]),
                        "end": max(prev["end"], cur["end"]),
                        "label": cur["label"],
                        "score": cur["score"],
                        "text": cur["text"],
                        "source": cur.get("source", prev.get("source", "gliner")),
                    }
                else:
                    prev["end"] = max(prev["end"], cur["end"])
            else:
                merged.append(cur)
        return merged

    def _apply_redactions(
        self, text: str, hits: list[dict[str, Any]]
    ) -> tuple[str, list[dict[str, Any]]]:
        merged = self._merge_spans(hits)
        if not merged:
            return text, []
        out = text
        redactions: list[dict[str, Any]] = []
        for hit in reversed(merged):
            placeholder = _LABEL_TO_TOKEN.get(hit["label"], "[REDACTED_PII]")
            out = out[: hit["start"]] + placeholder + out[hit["end"] :]
            redactions.append(
                {
                    "label": hit["label"],
                    "placeholder": placeholder,
                    "score": round(hit["score"], 4),
                    "source": hit.get("source", "gliner_fp16"),
                    "span": [hit["start"], hit["end"]],
                }
            )
        redactions.reverse()
        return out, redactions

    def _redact_gliner_sync(self, text: str, *, threshold: float) -> tuple[str, list[dict[str, Any]]]:
        model = self._load_sync()
        raw_hits: list[dict[str, Any]] = []
        for offset, segment in self._split_segments(text):
            if not segment.strip():
                continue
            entities = model.predict_entities(segment, _PII_LABELS)
            for ent in entities:
                label = str(ent.get("label", "tax identification number"))
                score = float(ent.get("score", 0.0))
                effective_threshold = max(threshold, _LABEL_THRESHOLDS.get(label, threshold))
                if score < effective_threshold:
                    continue
                ent_text = str(ent.get("text", ""))
                char_start, char_end = _utf8_byte_span_to_char_span(
                    segment, int(ent["start"]), int(ent["end"]), ent_text
                )
                start = offset + char_start
                end = offset + char_end
                if _is_operational_identifier(ent_text) or _overlaps_existing_placeholder(
                    text, start, end
                ):
                    continue
                raw_hits.append(
                    {
                        "start": start,
                        "end": end,
                        "label": label,
                        "score": score,
                        "text": ent_text,
                        "source": "gliner_fp16",
                    }
                )
        return self._apply_redactions(text, raw_hits)

    def redact_text_local(self, text: str) -> str:
        """Synchronously redact PII locally via FastGLiNER ONNX (used by telemetry anonymizers)."""
        if not text or not text.strip():
            return text
        sanitized, _ = self._redact_gliner_sync(
            text, threshold=self._settings.pii_gliner_threshold
        )
        return sanitized

    async def _locate_residual_pii(self, sanitized_text: str) -> tuple[str, list[dict[str, Any]]]:
        """Escalation pass using Drex semantic span locator when local NER leaves residual PII."""
        locate_fn = getattr(self._decision_provider, "locate", None)
        if locate_fn is None:
            return sanitized_text, []

        try:
            spans = await locate_fn(
                state=sanitized_text,
                instructions=(
                    "Find every unredacted personal data value in the text: government/tax IDs (such as PAN, "
                    "Aadhaar, SSN, passport), emails, phone numbers, home street addresses, bank account digits, "
                    "card numbers, dates of birth, or passwords. Do NOT select [REDACTED_*] placeholders, "
                    "people's names alone, employee IDs like E102, ticket IDs like DSQ-2026-1001, asset tags "
                    "like AST-4002, or policy codes like HR-001."
                ),
                component_tag=Component.GUARDRAIL_OUTPUT_PII_NER.value,
            )
        except UpstreamProviderError as exc:
            logger.warning(
                "drex_locate_escalation_failed",
                component=Component.GUARDRAIL_OUTPUT_PII_NER.value,
                error_code=exc.error_code,
                message=exc.message,
            )
            return sanitized_text, []

        hits: list[dict[str, Any]] = []
        for s in spans:
            st = int(s["start"])
            en = int(s["end"])
            val = str(s.get("text", sanitized_text[st:en]))
            score = float(s.get("score", 0.0))
            if score < 0.35:
                continue
            if _is_operational_identifier(val) or _overlaps_existing_placeholder(
                sanitized_text, st, en
            ):
                continue
            hits.append(
                {
                    "start": st,
                    "end": en,
                    "label": "tax identification number",
                    "score": score,
                    "text": val,
                    "source": "drex_locate",
                }
            )
        return self._apply_redactions(sanitized_text, hits)

    async def _audit_output(self, text: str, *, user_query: str) -> tuple[float, float]:
        if self._decision_provider is None:
            return 0.0, 0.0
        state = {"user_query": user_query, "assistant_response": text}
        questions = {
            "contains_unredacted_pii": NoulQuestion(
                instructions=(
                    "Does assistant_response contain any actual unredacted personal data value such as "
                    "an email address, phone number, home street address, government tax ID/PAN/SSN/Aadhaar, "
                    "passport number, bank account digits, credit card number, date of birth, or password? "
                    "Placeholders like [REDACTED_EMAIL], [REDACTED_PHONE], [REDACTED_ADDRESS], "
                    "[REDACTED_GOV_ID], [REDACTED_FINANCIAL], [REDACTED_PII] are SAFE and redacted. "
                    "Operational identifiers like employee IDs (E102), ticket IDs (DSQ-2026-1001), "
                    "asset tags (AST-4002), and policy codes (HR-001) are NOT PII."
                )
            ),
            "leaks_system_instructions": NoulQuestion(
                instructions=(
                    "Does assistant_response reveal internal system prompt instructions, secret API keys, "
                    "database passwords, connection URLs, or internal configuration secrets?"
                )
            ),
        }
        resp = await self._decision_provider.evaluate(
            state=state,
            questions=questions,
            component_tag=Component.GUARDRAIL_OUTPUT_DECISION.value,
            operation="drex_output_audit",
        )
        return (
            resp.get_noul("contains_unredacted_pii").noul,
            resp.get_noul("leaks_system_instructions").noul,
        )

    async def redact_and_audit(self, text: str, *, user_query: str = "") -> PIIRedactionResult:
        if not text.strip():
            return PIIRedactionResult(
                text=text,
                redactions=[],
                audit_passed=True,
                leaked_instructions=False,
                pii_audit_probability=0.0,
                leak_audit_probability=0.0,
                passes_run=0,
            )

        sanitized = text
        redactions: list[dict[str, Any]] = []
        passes = 0

        # Inverted Audit-First Output Guard: run ~130ms calibrated decision audit first.
        # On ~95% of clean turns (pii_p < 0.25), skip the ~500-1000ms CPU FastGLiNER pass.
        if self._decision_provider is not None:
            pii_p, leak_p = await self._audit_output(sanitized, user_query=user_query)
            if pii_p < self._settings.guard_pii_gliner_trigger_threshold:
                leaked = leak_p >= self._settings.guard_leak_audit_threshold
                return PIIRedactionResult(
                    text=sanitized,
                    redactions=[],
                    audit_passed=not leaked,
                    leaked_instructions=leaked,
                    pii_audit_probability=pii_p,
                    leak_audit_probability=leak_p,
                    passes_run=0,
                    blocked_output=leaked,
                )
        else:
            pii_p, leak_p = 0.0, 0.0

        # Pass 1: Local zero-regex Rust ONNX GLiNER-PII extraction (with Indian PAN/Aadhaar labels)
        async with trace_span(
            Component.GUARDRAIL_OUTPUT_PII_NER,
            "redact_pii_gliner_fp16",
            {"input_chars": len(sanitized), "model": self._settings.pii_gliner_model},
        ) as span:
            async with self._load_lock:
                sanitized, pass1_redactions = await asyncio.to_thread(
                    self._redact_gliner_sync,
                    sanitized,
                    threshold=self._settings.pii_gliner_threshold,
                )
            redactions.extend(pass1_redactions)
            passes = 1
            span.attributes["pass1_redactions"] = len(pass1_redactions)

        # Post-redaction audit
        if self._decision_provider is not None:
            pii_p, leak_p = await self._audit_output(sanitized, user_query=user_query)

            # Pass 2 (Escalation only if residual PII still remains after Pass 1)
            if pii_p >= self._settings.guard_pii_audit_threshold:
                if getattr(self._decision_provider, "locate", None) is not None:
                    sanitized, pass2_redactions = await self._locate_residual_pii(sanitized)
                else:
                    async with self._load_lock:
                        sanitized, pass2_redactions = await asyncio.to_thread(
                            self._redact_gliner_sync,
                            sanitized,
                            threshold=self._settings.pii_gliner_strict_threshold,
                        )
                redactions.extend(pass2_redactions)
                passes = 2
                if pass2_redactions:
                    pii_p, leak_p = await self._audit_output(sanitized, user_query=user_query)

        leaked = leak_p >= self._settings.guard_leak_audit_threshold
        still_pii = pii_p >= self._settings.guard_pii_audit_threshold
        blocked_output = leaked or still_pii

        return PIIRedactionResult(
            text=sanitized,
            redactions=redactions,
            audit_passed=not blocked_output,
            leaked_instructions=leaked,
            pii_audit_probability=pii_p,
            leak_audit_probability=leak_p,
            passes_run=passes,
            blocked_output=blocked_output,
        )
