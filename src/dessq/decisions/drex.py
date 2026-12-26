"""Nace.AI Drex Max v2.5 decision provider (POST /v1/systemone)."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from dessq.config import Settings
from dessq.decisions.base import DecisionQuestion, DecisionResponse, parse_decision_answers
from dessq.errors import Component, ConfigurationError, UpstreamProviderError
from dessq.observability.tracing import trace_span


class DrexDecisionProvider:
    """Client for Nace.AI Drex decision models using pinned versioned IDs."""

    provider_name = "nace_drex"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        api_key = settings.nace_api_key.get_secret_value().strip()
        if not api_key:
            raise ConfigurationError(
                component=Component.GUARDRAIL_INPUT_DECISION,
                error_code="NACE_API_KEY_MISSING",
                message="NACE_API_KEY is required when DECISION_PROVIDER=drex.",
            )
        self._api_key = api_key
        self._base_url = settings.nace_base_url.rstrip("/")
        self.model = settings.drex_model
        self._external_client = client

    async def evaluate(
        self,
        *,
        state: str | dict[str, Any],
        questions: dict[str, DecisionQuestion],
        component_tag: str = Component.GUARDRAIL_INPUT_DECISION.value,
        operation: str = "drex_evaluate",
    ) -> DecisionResponse:
        url = f"{self._base_url}/v1/systemone"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "X-Nace-Legend": "array",
        }
        payload = {
            "model": self.model,
            "state": state,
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
                # Retry strictly transient capacity/rate-limit responses (429/503/529)
                for attempt in range(3):
                    try:
                        resp = await client.post(url, headers=headers, json=payload)
                    except httpx.HTTPError as exc:
                        last_exc = exc
                        if attempt < 2:
                            await asyncio.sleep(0.35 * (2**attempt))
                            continue
                        raise UpstreamProviderError(
                            component=component,
                            error_code="DREX_NETWORK_ERROR",
                            message=f"Nace Drex request failed: {type(exc).__name__}",
                            retryable=True,
                            detail={"reason": str(exc)},
                        ) from exc

                    req_id = resp.headers.get("x-request-id") or resp.headers.get("request-id")
                    span.upstream_status = resp.status_code
                    span.upstream_request_id = req_id

                    if resp.status_code in (429, 503, 529) and attempt < 2:
                        await asyncio.sleep(0.4 * (2**attempt))
                        continue
                    if resp.status_code >= 400:
                        raise UpstreamProviderError(
                            component=component,
                            error_code=f"DREX_HTTP_{resp.status_code}",
                            message=f"Nace Drex returned HTTP {resp.status_code}",
                            upstream_status=resp.status_code,
                            upstream_request_id=req_id,
                            retryable=resp.status_code in (429, 503, 529),
                            detail={"body_preview": resp.text[:300]},
                        )

                    data = resp.json()
                    answers = parse_decision_answers(data.get("answers", {}))
                    usage = data.get("usage", {})
                    result = DecisionResponse(
                        model=str(data.get("model", self.model)),
                        answers=answers,
                        evaluation_time_ms=float(data.get("evaluation_time_ms", 0.0)),
                        request_id=data.get("request_id") or req_id,
                        input_tokens=usage.get("input_tokens"),
                        raw_usage=usage,
                    )
                    span.upstream_request_id = result.request_id
                    span.attributes["resolved_model"] = result.model
                    span.attributes["eval_time_ms"] = round(result.evaluation_time_ms, 2)
                    span.attributes["input_tokens"] = result.input_tokens
                    return result

                raise UpstreamProviderError(
                    component=component,
                    error_code="DREX_RETRY_EXHAUSTED",
                    message=f"Nace Drex exhausted retries: {last_exc}",
                    retryable=True,
                )
            finally:
                if self._external_client is None:
                    await client.aclose()

    async def locate(
        self,
        *,
        state: str,
        instructions: str,
        component_tag: str = Component.GUARDRAIL_OUTPUT_PII_NER.value,
    ) -> list[dict[str, Any]]:
        """Locate exact character spans in text using Nace's dedicated drex-max-locate endpoint."""
        url = f"{self._base_url}/v1/locate"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = {"state": state, "instructions": instructions}
        component = (
            Component(component_tag)
            if component_tag in Component._value2member_map_
            else Component.GUARDRAIL_OUTPUT_PII_NER
        )
        async with trace_span(
            component,
            "drex_locate_spans",
            {"provider": self.provider_name, "state_chars": len(state)},
        ) as span:
            client = self._external_client or httpx.AsyncClient(timeout=25.0)
            try:
                resp = await client.post(url, headers=headers, json=payload)
                req_id = resp.headers.get("x-request-id") or resp.headers.get("request-id")
                span.upstream_status = resp.status_code
                span.upstream_request_id = req_id
                if resp.status_code >= 400:
                    raise UpstreamProviderError(
                        component=component,
                        error_code=f"DREX_LOCATE_HTTP_{resp.status_code}",
                        message=f"Nace Drex Locate returned HTTP {resp.status_code}",
                        upstream_status=resp.status_code,
                        upstream_request_id=req_id,
                        retryable=resp.status_code in (429, 503),
                        detail={"body_preview": resp.text[:300]},
                    )
                body = resp.json()
                spans = body.get("answers", {}).get("q", {}).get("spans", []) or []
                span.attributes["spans_found"] = len(spans)
                span.attributes["eval_time_ms"] = round(float(body.get("evaluation_time_ms", 0.0)), 2)
                return spans
            except httpx.HTTPError as exc:
                raise UpstreamProviderError(
                    component=component,
                    error_code="DREX_LOCATE_NETWORK_ERROR",
                    message=f"Nace Drex Locate failed: {type(exc).__name__}",
                    retryable=True,
                    detail={"reason": str(exc)},
                ) from exc
            finally:
                if self._external_client is None:
                    await client.aclose()
