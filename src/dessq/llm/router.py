"""Dual-model Sarvam AI v2 router (sarvam-105b-conversations vs deepseekv4.1-flash-1214)."""

from __future__ import annotations

from typing import Literal

import httpx
from langchain_openai import ChatOpenAI

from dessq.config import Settings
from dessq.errors import Component, ConfigurationError

ComplexityTier = Literal["simple", "complex"]


class SarvamLLMRouter:
    """Routes simple turns to sarvam-105b-conversations and complex turns to deepseekv4.1-flash-1214 on Sarvam AI /v2."""

    def __init__(
        self,
        settings: Settings,
        *,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        api_key = settings.sarvam_api_key.get_secret_value().strip()
        if not api_key:
            raise ConfigurationError(
                component=Component.AGENT_LLM_SARVAM,
                error_code="SARVAM_API_KEY_MISSING",
                message="SARVAM_API_KEY is required for Sarvam AI LLM routing.",
            )
        self._api_key = api_key
        self._base_url = settings.sarvam_base_url.rstrip("/")
        self.fast_model_id = settings.sarvam_fast_model
        self.complex_model_id = settings.sarvam_complex_model
        self._http_client = http_client

    def provider_component(self, tier: ComplexityTier) -> Component:
        del tier
        return Component.AGENT_LLM_SARVAM

    def select_model_id(self, tier: ComplexityTier) -> str:
        return self.complex_model_id if tier == "complex" else self.fast_model_id

    def get_chat_model(
        self,
        tier: ComplexityTier,
        *,
        complexity_score: float = 0.0,
    ) -> tuple[str, ChatOpenAI]:
        """Return (model_id, ChatOpenAI) tuned for the Drex/Gemini-routed complexity tier."""
        common_kwargs: dict[str, object] = {}
        if self._http_client is not None:
            common_kwargs["http_async_client"] = self._http_client

        if tier == "complex":
            effort = "medium" if complexity_score >= 2.2 else "low"
            model_id = self.complex_model_id
            llm = ChatOpenAI(
                model=model_id,
                base_url=self._base_url,
                api_key=self._api_key,
                temperature=0.3,
                max_tokens=4096,
                timeout=60.0,
                max_retries=3,
                extra_body={"reasoning_effort": effort},
                **common_kwargs,
            )
            return model_id, llm

        model_id = self.fast_model_id
        llm = ChatOpenAI(
            model=model_id,
            base_url=self._base_url,
            api_key=self._api_key,
            temperature=0.3,
            max_tokens=2048,
            timeout=45.0,
            max_retries=3,
            **common_kwargs,
        )
        return model_id, llm
