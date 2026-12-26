"""Factory creating the configured DecisionProvider instance."""

from __future__ import annotations

import httpx

from dessq.config import Settings
from dessq.decisions.base import DecisionProvider
from dessq.decisions.drex import DrexDecisionProvider
from dessq.decisions.gemini_decision import GeminiDecisionProvider
from dessq.decisions.sarvam_prism import SarvamPrismDecisionProvider


def create_decision_provider(
    settings: Settings,
    *,
    client: httpx.AsyncClient | None = None,
) -> DecisionProvider:
    if settings.decision_provider == "gemini":
        return GeminiDecisionProvider(settings, client=client)
    if settings.decision_provider == "sarvam_prism":
        return SarvamPrismDecisionProvider(settings)
    return DrexDecisionProvider(settings, client=client)
