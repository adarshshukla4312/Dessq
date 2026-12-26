"""Factory creating the configured DecisionProvider instance."""

from __future__ import annotations

from dessq.config import Settings
from dessq.decisions.base import DecisionProvider
from dessq.decisions.drex import DrexDecisionProvider
from dessq.decisions.sarvam_prism import SarvamPrismDecisionProvider


def create_decision_provider(settings: Settings) -> DecisionProvider:
    if settings.decision_provider == "sarvam_prism":
        return SarvamPrismDecisionProvider(settings)
    return DrexDecisionProvider(settings)
