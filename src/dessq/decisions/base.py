"""Typed contracts for System-1 calibrated decision models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


@dataclass(frozen=True)
class NoulQuestion:
    instructions: str
    type: Literal["noul"] = "noul"

    def to_payload(self) -> dict[str, Any]:
        return {"type": "noul", "instructions": self.instructions}


@dataclass(frozen=True)
class ChoiceQuestion:
    instructions: str
    criteria: dict[str, str | None]
    type: Literal["choice"] = "choice"

    def to_payload(self) -> dict[str, Any]:
        return {
            "type": "choice",
            "instructions": self.instructions,
            "criteria": self.criteria,
        }


@dataclass(frozen=True)
class ScoreQuestion:
    instructions: str
    criteria: list[str]
    type: Literal["score"] = "score"

    def to_payload(self) -> dict[str, Any]:
        return {
            "type": "score",
            "instructions": self.instructions,
            "criteria": self.criteria,
        }


DecisionQuestion = NoulQuestion | ChoiceQuestion | ScoreQuestion


@dataclass(frozen=True)
class NoulAnswer:
    noul: float
    confidence: float
    type: Literal["noul"] = "noul"


@dataclass(frozen=True)
class ChoiceAnswer:
    choice: str
    confidence: float
    probabilities: dict[str, float]
    type: Literal["choice"] = "choice"


@dataclass(frozen=True)
class ScoreAnswer:
    score: float
    confidence: float
    legend: list[str]
    probabilities: dict[str, float]
    type: Literal["score"] = "score"


DecisionAnswer = NoulAnswer | ChoiceAnswer | ScoreAnswer


@dataclass(frozen=True)
class DecisionResponse:
    model: str
    answers: dict[str, DecisionAnswer]
    evaluation_time_ms: float
    request_id: str | None = None
    input_tokens: int | None = None
    raw_usage: dict[str, Any] = field(default_factory=dict)

    def get_noul(self, key: str) -> NoulAnswer:
        ans = self.answers[key]
        if not isinstance(ans, NoulAnswer):
            raise TypeError(f"Expected NoulAnswer for '{key}', got {type(ans).__name__}")
        return ans

    def get_choice(self, key: str) -> ChoiceAnswer:
        ans = self.answers[key]
        if not isinstance(ans, ChoiceAnswer):
            raise TypeError(f"Expected ChoiceAnswer for '{key}', got {type(ans).__name__}")
        return ans

    def get_score(self, key: str) -> ScoreAnswer:
        ans = self.answers[key]
        if not isinstance(ans, ScoreAnswer):
            raise TypeError(f"Expected ScoreAnswer for '{key}', got {type(ans).__name__}")
        return ans


def parse_decision_answers(raw_answers: dict[str, Any]) -> dict[str, DecisionAnswer]:
    parsed: dict[str, DecisionAnswer] = {}
    for key, val in raw_answers.items():
        qtype = val.get("type")
        if qtype == "noul":
            prob = float(val["noul"])
            parsed[key] = NoulAnswer(noul=prob, confidence=float(val.get("confidence", prob)))
        elif qtype == "choice":
            parsed[key] = ChoiceAnswer(
                choice=str(val["choice"]),
                confidence=float(val.get("confidence", 0.0)),
                probabilities={k: float(v) for k, v in val.get("probabilities", {}).items()},
            )
        elif qtype == "score":
            legend_raw = val.get("legend", [])
            if isinstance(legend_raw, dict):
                legend = [legend_raw[k] for k in sorted(legend_raw.keys(), key=int)]
            else:
                legend = [str(item) for item in legend_raw]
            parsed[key] = ScoreAnswer(
                score=float(val["score"]),
                confidence=float(val.get("confidence", 0.0)),
                legend=legend,
                probabilities={str(k): float(v) for k, v in val.get("probabilities", {}).items()},
            )
        else:
            raise ValueError(f"Unsupported decision answer type '{qtype}' for key '{key}'")
    return parsed


class DecisionProvider(Protocol):
    model: str
    provider_name: str

    async def evaluate(
        self,
        *,
        state: str | dict[str, Any],
        questions: dict[str, DecisionQuestion],
        component_tag: str = "guardrail.input.decision",
        operation: str = "evaluate",
    ) -> DecisionResponse:
        ...
