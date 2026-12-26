"""Google Gemini Decision 2 provider (POST /v1beta/decisions)."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import httpx

from dessq.config import Settings
from dessq.decisions.base import DecisionQuestion, DecisionResponse, parse_decision_answers
from dessq.errors import Component, ConfigurationError, UpstreamProviderError
from dessq.observability.tracing import trace_span


class GeminiDecisionProvider:
    """Client for Google Gemini Decisions API (gemini-decision-2, v1beta)."""

    provider_name = "google_gemini_decisions"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        api_key = settings.resolved_gemini_api_key
        if not api_key:
            raise ConfigurationError(
                component=Component.GUARDRAIL_INPUT_DECISION,
                error_code="GEMINI_API_KEY_MISSING",
                message="GEMINI_API_KEY (or GOOGLE_AI_STUDIO_API) is required when DECISION_PROVIDER=gemini.",
            )
        self._api_key = api_key
        self._base_url = settings.gemini_base_url.rstrip("/")
        self.model = settings.gemini_decision_model
        self._external_client = client

    async def evaluate(
        self,
        *,
        state: str | dict[str, Any],
        questions: dict[str, DecisionQuestion],
        component_tag: str = Component.GUARDRAIL_INPUT_DECISION.value,
        operation: str = "gemini_decision_evaluate",
    ) -> DecisionResponse:
        url = f"{self._base_url}/v1beta/decisions"
        headers = {
            "x-goog-api-key": self._api_key,
            "Content-Type": "application/json",
        }
        decision_input = state if isinstance(state, str) else json.dumps(state, ensure_ascii=False)
        payload = {
            "model": self.model,
            "input": decision_input,
            "questions": {k: q.to_payload() for k, q in questions.items()},
        }
        component = (
            Component(component_tag)
            if component_tag in Component._value2member_map_
            else Component.GUARDRAIL_INPUT_DECISION
        )

        async with trace_span(
            component,
            operation,
            {
                "provider": self.provider_name,
                "model": self.model,
                "question_keys": list(questions.keys()),
            },
        ) as span:
            client = self._external_client or httpx.AsyncClient(timeout=25.0)
            try:
                last_exc: Exception | None = None
                for attempt in range(3):
                    t0 = time.perf_counter()
                    try:
                        resp = await client.post(url, headers=headers, json=payload)
                    except httpx.HTTPError as exc:
                        last_exc = exc
                        if attempt < 2:
                            await asyncio.sleep(0.35 * (2**attempt))
                            continue
                        raise UpstreamProviderError(
                            component=component,
                            error_code="GEMINI_DECISION_NETWORK_ERROR",
                            message=f"Gemini Decisions request failed: {type(exc).__name__}",
                            retryable=True,
                            detail={"reason": str(exc)},
                        ) from exc

                    req_id = resp.headers.get("x-request-id") or resp.headers.get("x-goog-request-id")
                    span.upstream_status = resp.status_code
                    span.upstream_request_id = req_id

                    if resp.status_code in (429, 503) and attempt < 2:
                        await asyncio.sleep(0.4 * (2**attempt))
                        continue
                    if resp.status_code >= 400:
                        raise UpstreamProviderError(
                            component=component,
                            error_code=f"GEMINI_DECISION_HTTP_{resp.status_code}",
                            message=f"Gemini Decisions returned HTTP {resp.status_code}",
                            upstream_status=resp.status_code,
                            upstream_request_id=req_id,
                            retryable=resp.status_code in (429, 503),
                            detail={"body_preview": resp.text[:300]},
                        )

                    eval_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                    data = resp.json()
                    answers = parse_decision_answers(data.get("answers", {}))
                    usage = data.get("usage", {})
                    input_tokens = usage.get("total_input_tokens") or usage.get("input_tokens")
                    result = DecisionResponse(
                        model=self.model,
                        answers=answers,
                        evaluation_time_ms=eval_ms,
                        request_id=req_id,
                        input_tokens=input_tokens,
                        raw_usage=usage,
                    )
                    span.attributes["resolved_model"] = self.model
                    span.attributes["eval_time_ms"] = eval_ms
                    span.attributes["input_tokens"] = input_tokens
                    return result

                raise UpstreamProviderError(
                    component=component,
                    error_code="GEMINI_DECISION_RETRY_EXHAUSTED",
                    message=f"Gemini Decisions exhausted retries: {last_exc}",
                    retryable=True,
                )
            finally:
                if self._external_client is None:
                    await client.aclose()
