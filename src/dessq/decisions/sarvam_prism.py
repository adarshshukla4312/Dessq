"""Swappable Sarvam Prism decision model provider (POST /v2/systemone)."""

from __future__ import annotations

from typing import Any

import httpx

from dessq.config import Settings
from dessq.decisions.base import DecisionQuestion, DecisionResponse, parse_decision_answers
from dessq.errors import Component, ConfigurationError, UpstreamProviderError
from dessq.observability.tracing import trace_span


class SarvamPrismDecisionProvider:
    """Adapter for Sarvam AI Prism (/v2/systemone) using the same DecisionProvider protocol."""

    provider_name = "sarvam_prism"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        api_key = settings.sarvam_api_key.get_secret_value().strip()
        if not api_key:
            raise ConfigurationError(
                component=Component.GUARDRAIL_INPUT_DECISION,
                error_code="SARVAM_API_KEY_MISSING",
                message="SARVAM_API_KEY is required when DECISION_PROVIDER=sarvam_prism.",
            )
        self._api_key = api_key
        self._base_url = settings.sarvam_base_url.rstrip("/")
        self.model = settings.sarvam_decision_model
        self._external_client = client

    async def evaluate(
        self,
        *,
        state: str | dict[str, Any],
        questions: dict[str, DecisionQuestion],
        component_tag: str = Component.GUARDRAIL_INPUT_DECISION.value,
        operation: str = "sarvam_prism_evaluate",
    ) -> DecisionResponse:
        url = f"{self._base_url}/systemone"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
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
                resp = await client.post(url, headers=headers, json=payload)
                req_id = resp.headers.get("x-request-id") or resp.headers.get("request-id")
                span.upstream_status = resp.status_code
                span.upstream_request_id = req_id
                if resp.status_code >= 400:
                    raise UpstreamProviderError(
                        component=component,
                        error_code=f"SARVAM_PRISM_HTTP_{resp.status_code}",
                        message=f"Sarvam Prism returned HTTP {resp.status_code}",
                        upstream_status=resp.status_code,
                        upstream_request_id=req_id,
                        retryable=resp.status_code in (429, 503, 504),
                        detail={"body_preview": resp.text[:300]},
                    )
                data = resp.json()
                usage = data.get("usage", {})
                result = DecisionResponse(
                    model=str(data.get("model", self.model)),
                    answers=parse_decision_answers(data.get("answers", {})),
                    evaluation_time_ms=float(data.get("evaluation_time_ms", 0.0)),
                    request_id=data.get("request_id") or req_id,
                    input_tokens=usage.get("input_tokens"),
                    raw_usage=usage,
                )
                span.attributes["resolved_model"] = result.model
                return result
            except httpx.HTTPError as exc:
                raise UpstreamProviderError(
                    component=component,
                    error_code="SARVAM_PRISM_NETWORK_ERROR",
                    message=f"Sarvam Prism request failed: {type(exc).__name__}",
                    retryable=True,
                    detail={"reason": str(exc)},
                ) from exc
            finally:
                if self._external_client is None:
                    await client.aclose()
