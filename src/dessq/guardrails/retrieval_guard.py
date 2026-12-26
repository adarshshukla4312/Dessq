"""Calibrated RAG chunk reranker and answerability gate using Drex Max v2.5."""

from __future__ import annotations

from dataclasses import dataclass, replace

from dessq.config import Settings
from dessq.decisions.base import DecisionProvider, NoulQuestion
from dessq.errors import Component
from dessq.observability.tracing import trace_span
from dessq.rag.store import RetrievedChunk


@dataclass(frozen=True)
class RetrievalGuardResult:
    chunks: list[RetrievedChunk]
    answerable: bool
    answerability_probability: float
    decision_model: str


class RetrievalGuardAndReranker:
    """Reranks hybrid RAG candidates and blocks ungrounded speculation."""

    def __init__(self, provider: DecisionProvider, settings: Settings) -> None:
        self._provider = provider
        self._settings = settings

    async def rerank_and_gate(
        self,
        query: str,
        candidates: list[RetrievedChunk],
        *,
        max_chunks: int = 4,
    ) -> RetrievalGuardResult:
        if not candidates:
            return RetrievalGuardResult(
                chunks=[],
                answerable=False,
                answerability_probability=0.0,
                decision_model=self._provider.model,
            )

        limited = candidates[:6]
        state_chunks = {
            f"chunk_{idx}": {
                "citation": f"{c.doc_id} {c.section_code}",
                "heading": c.section_heading,
                "text": c.content,
            }
            for idx, c in enumerate(limited)
        }
        state = {"employee_question": query, "candidate_policy_chunks": state_chunks}

        questions: dict[str, NoulQuestion] = {
            "is_answerable_from_context": NoulQuestion(
                instructions=(
                    "Can the specific policy question asked by the employee be factually answered "
                    "using ONLY the provided candidate_policy_chunks without inventing new policies "
                    "or extrapolating unrelated rules? Answer NO if the question asks about a benefit, "
                    "allowance, or rule that is not actually addressed in these chunks."
                )
            )
        }
        for idx in range(len(limited)):
            questions[f"chunk_{idx}_relevant"] = NoulQuestion(
                instructions=(
                    f"Is candidate_policy_chunks.chunk_{idx} directly relevant and useful "
                    "for answering employee_question?"
                )
            )

        async with trace_span(
            Component.GUARDRAIL_RETRIEVAL_DECISION,
            "rerank_and_gate",
            {"candidates_in": len(limited)},
        ) as span:
            resp = await self._provider.evaluate(
                state=state,
                questions=questions,
                component_tag=Component.GUARDRAIL_RETRIEVAL_DECISION.value,
                operation="drex_retrieval_guard",
            )
            answerability = resp.get_noul("is_answerable_from_context").noul
            scored: list[RetrievedChunk] = []
            for idx, chunk in enumerate(limited):
                rel = resp.get_noul(f"chunk_{idx}_relevant").noul
                scored.append(replace(chunk, rerank_score=rel))

            scored.sort(key=lambda c: c.rerank_score or 0.0, reverse=True)
            selected = [c for c in scored if (c.rerank_score or 0.0) >= 0.30][:max_chunks]
            if not selected and answerability >= self._settings.guard_answerability_threshold:
                selected = scored[:2]

            answerable = answerability >= self._settings.guard_answerability_threshold
            span.attributes.update(
                {
                    "answerable": answerable,
                    "answerability_p": round(answerability, 4),
                    "chunks_out": len(selected),
                    "top_rerank": round(scored[0].rerank_score or 0.0, 4) if scored else 0.0,
                }
            )
            return RetrievalGuardResult(
                chunks=selected,
                answerable=answerable,
                answerability_probability=answerability,
                decision_model=resp.model,
            )
