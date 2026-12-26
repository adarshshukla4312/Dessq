"""Typed state definition for the Dessq LangGraph workflow."""

from __future__ import annotations

from typing import Any, TypedDict


class HelpdeskState(TypedDict, total=False):
    user_message: str
    session_id: str | None
    channel: str
    chat_history: list[dict[str, str]]

    # Input guardrail & complexity router outputs
    guardrail_verdict: str
    guardrail_allowed: bool
    guardrail_reason: str
    domain_scope: str
    complexity_tier: str
    complexity_score: float
    needs_rag: bool
    needs_employee_db: bool
    mcp_prefetch_intent: str
    routed_model: str
    input_guard_detail: dict[str, Any]

    # Retrieval & reranking outputs
    prefetched_rag_candidates: list[Any]
    policy_chunks: list[dict[str, Any]]
    citations: list[dict[str, Any]]
    retrieval_answerable: bool
    retrieval_answerability_p: float

    # Tool & ticket outputs
    tool_calls_made: list[dict[str, Any]]
    created_tickets: list[dict[str, Any]]

    # Draft & final guarded response
    draft_answer: str
    final_answer: str
    pii_redactions: list[dict[str, Any]]
    output_guard_detail: dict[str, Any]
    status: str
