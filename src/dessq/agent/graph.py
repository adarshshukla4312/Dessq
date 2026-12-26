"""LangGraph 1.3 workflow orchestrating guardrails, hybrid RAG, read-only MCP, tickets, and Sarvam routing."""

from __future__ import annotations

import asyncio
import json
from collections import OrderedDict
from threading import Lock
from typing import Any, Literal

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from dessq.agent.prompts import (
    HELPDESK_SYSTEM_PROMPT,
    REFUSAL_ABUSE,
    REFUSAL_INJECTION,
    REFUSAL_OUT_OF_SCOPE,
    REFUSAL_OUTPUT_LEAK,
    REFUSAL_UNANSWERABLE,
)
from dessq.agent.state import HelpdeskState
from dessq.errors import Component, GuardrailBlockedError, UpstreamProviderError
from dessq.guardrails.input_guard import InputGuardAndRouter
from dessq.guardrails.pii_redactor import NeuralPIIRedactor
from dessq.guardrails.retrieval_guard import RetrievalGuardAndReranker
from dessq.guardrails.tool_guard import ToolCallGuard
from dessq.llm.router import SarvamLLMRouter
from dessq.mcp.client import DessqMCPClient
from dessq.observability.langsmith_bridge import LangSmithBridge
from dessq.observability.tracing import get_current_trace, trace_span
from dessq.rag.store import PolicyVectorStore
from dessq.tickets.service import TicketCategory, TicketPriority, TicketService


class _PolicySearchArgs(BaseModel):
    query: str = Field(description="Natural-language HR or IT policy question to search.")
    category: Literal["HR", "IT"] | None = Field(
        default=None, description="Optional category filter ('HR' or 'IT')."
    )


class _CreateTicketArgs(BaseModel):
    employee_id: str = Field(description="Employee ID such as E102.")
    category: Literal["HR", "IT"] = Field(description="Ticket domain: HR or IT.")
    priority: Literal["LOW", "MEDIUM", "HIGH", "URGENT"] = Field(
        description="Priority level aligned with IT-003 §1.1."
    )
    subject: str = Field(description="Concise ticket subject line.")
    description: str = Field(description="Detailed issue summary for the support team.")


def _extract_usage(response: Any) -> dict[str, Any]:
    meta = getattr(response, "usage_metadata", None)
    if isinstance(meta, dict):
        return {
            "input_tokens": meta.get("input_tokens"),
            "output_tokens": meta.get("output_tokens"),
            "total_tokens": meta.get("total_tokens"),
        }
    rm = getattr(response, "response_metadata", None) or {}
    tu = rm.get("token_usage") or {}
    return {
        "input_tokens": tu.get("prompt_tokens"),
        "output_tokens": tu.get("completion_tokens"),
        "total_tokens": tu.get("total_tokens"),
    }


def _extract_text_content(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
        return "\n".join(parts).strip()
    return str(content or "").strip()


class _SessionMemory:
    """Bounded LRU store of already-guarded conversation turns keyed by session_id."""

    def __init__(self, *, max_sessions: int = 256, max_messages: int = 6) -> None:
        self._max_sessions = max_sessions
        self._max_messages = max_messages
        self._store: OrderedDict[str, list[dict[str, str]]] = OrderedDict()
        self._lock = Lock()

    def get(self, session_id: str | None) -> list[dict[str, str]]:
        if not session_id:
            return []
        with self._lock:
            items = self._store.get(session_id)
            if not items:
                return []
            self._store.move_to_end(session_id)
            return list(items)

    def append_turn(self, session_id: str | None, user_text: str, assistant_text: str) -> None:
        if not session_id or not user_text.strip() or not assistant_text.strip():
            return
        with self._lock:
            history = list(self._store.get(session_id, []))
            history.append({"role": "user", "content": user_text.strip()[:1200]})
            history.append({"role": "assistant", "content": assistant_text.strip()[:1200]})
            self._store[session_id] = history[-self._max_messages :]
            self._store.move_to_end(session_id)
            while len(self._store) > self._max_sessions:
                self._store.popitem(last=False)


def _format_history_context(history: list[dict[str, str]] | None, *, max_messages: int = 4) -> str:
    """Format the most recent turns concisely for Stage-1 routing and ToolCallGuard."""
    if not history:
        return ""
    lines: list[str] = []
    for item in history[-max_messages:]:
        role = "User" if item.get("role") == "user" else "Assistant"
        content = (item.get("content") or "").strip().replace("\n", " ")[:480]
        if content:
            lines.append(f"{role}: {content}")
    return "\n".join(lines)


class HelpdeskAgent:
    """End-to-end guardrailed LangGraph HR/IT helpdesk agent."""

    def __init__(
        self,
        *,
        input_guard: InputGuardAndRouter,
        retrieval_guard: RetrievalGuardAndReranker,
        tool_guard: ToolCallGuard,
        pii_redactor: NeuralPIIRedactor,
        vector_store: PolicyVectorStore,
        mcp_client: DessqMCPClient,
        ticket_service: TicketService,
        llm_router: SarvamLLMRouter,
        langsmith_bridge: LangSmithBridge | None = None,
    ) -> None:
        self._input_guard = input_guard
        self._retrieval_guard = retrieval_guard
        self._tool_guard = tool_guard
        self._pii_redactor = pii_redactor
        self._vector_store = vector_store
        self._mcp_client = mcp_client
        self._ticket_service = ticket_service
        self._llm_router = llm_router
        self._langsmith = langsmith_bridge
        self._sessions = _SessionMemory()
        self._graph = self._compile_graph()

    def _compile_graph(self):
        builder = StateGraph(HelpdeskState)
        builder.add_node("input_guard_and_route", self._node_input_guard)
        builder.add_node("deterministic_refusal", self._node_deterministic_refusal)
        builder.add_node("retrieve_policies", self._node_retrieve_policies)
        builder.add_node("unanswerable_refusal", self._node_unanswerable_refusal)
        builder.add_node("agent_reason_and_act", self._node_reason_and_act)
        builder.add_node("output_guard_and_redact", self._node_output_guard)

        builder.add_edge(START, "input_guard_and_route")
        builder.add_conditional_edges(
            "input_guard_and_route",
            self._route_after_input_guard,
            {
                "refuse": "deterministic_refusal",
                "retrieve": "retrieve_policies",
                "reason": "agent_reason_and_act",
            },
        )
        builder.add_edge("deterministic_refusal", END)
        builder.add_conditional_edges(
            "retrieve_policies",
            self._route_after_retrieval,
            {
                "unanswerable": "unanswerable_refusal",
                "reason": "agent_reason_and_act",
            },
        )
        builder.add_edge("unanswerable_refusal", END)
        builder.add_edge("agent_reason_and_act", "output_guard_and_redact")
        builder.add_edge("output_guard_and_redact", END)
        return builder.compile()

    def _route_after_input_guard(self, state: HelpdeskState) -> str:
        if not state.get("guardrail_allowed", False):
            return "refuse"
        if state.get("needs_rag", False):
            return "retrieve"
        return "reason"

    def _route_after_retrieval(self, state: HelpdeskState) -> str:
        if not state.get("retrieval_answerable", True) and not state.get("needs_employee_db", False):
            return "unanswerable"
        return "reason"

    @staticmethod
    def _extract_employee_id(text: str) -> str | None:
        """Zero-regex structural scan for internal employee ID token E<digits> (e.g. E102)."""
        cleaned = (
            text.replace("?", " ")
            .replace("'s", " ")
            .replace(",", " ")
            .replace(".", " ")
        )
        for raw in cleaned.split():
            tok = raw.strip("()[]{}:;\"'")
            if 3 <= len(tok) <= 5 and tok[0] in ("E", "e") and tok[1:].isdigit():
                return tok.upper()
        return None

    async def _node_input_guard(self, state: HelpdeskState) -> dict[str, Any]:
        user_message = state["user_message"]
        history = state.get("chat_history") or []
        history_context = _format_history_context(history)

        # Stage-0 ONNX always inspects ONLY the raw current message (never diluted by prior turns).
        blocked_res, pg_p = await self._input_guard.check_stage0_prompt_guard(user_message)
        prefetched_rag: list[Any] = []

        if blocked_res is not None:
            result = blocked_res
        else:
            emp_id = self._extract_employee_id(user_message)
            is_short_followup = bool(history) and len(user_message.split()) <= 4
            if emp_id is None and not is_short_followup:
                # Overlap Stage-1 decision model with speculative Hybrid RAG (0ms extra RAG wait)
                dec_task = self._input_guard.evaluate(
                    user_message,
                    skip_stage0=True,
                    stage0_malicious_p=pg_p,
                    conversation_context=history_context or None,
                )
                rag_task = self._vector_store.hybrid_search(user_message, top_k=6)
                dec_out, rag_out = await asyncio.gather(
                    dec_task, rag_task, return_exceptions=True
                )
                if isinstance(dec_out, BaseException):
                    raise dec_out
                result = dec_out
                if not isinstance(rag_out, BaseException):
                    prefetched_rag = rag_out
            else:
                result = await self._input_guard.evaluate(
                    user_message,
                    skip_stage0=True,
                    stage0_malicious_p=pg_p,
                    conversation_context=history_context or None,
                )

        routed_model = self._llm_router.select_model_id(result.complexity_tier)
        ctx = get_current_trace()
        if ctx:
            ctx.routed_model = routed_model if result.allowed else None
            ctx.complexity_tier = result.complexity_tier
            ctx.guardrail_verdict = result.verdict
        return {
            "guardrail_verdict": result.verdict,
            "guardrail_allowed": result.allowed,
            "guardrail_reason": result.reason,
            "domain_scope": result.domain_scope,
            "complexity_tier": result.complexity_tier,
            "complexity_score": result.complexity_score,
            "needs_rag": result.needs_rag,
            "needs_employee_db": result.needs_employee_db,
            "mcp_prefetch_intent": result.mcp_prefetch_intent,
            "routed_model": routed_model if result.allowed else None,
            "input_guard_detail": result.to_dict(),
            "prefetched_rag_candidates": prefetched_rag if result.allowed and result.needs_rag else [],
            "policy_chunks": [],
            "citations": [],
            "tool_calls_made": [],
            "created_tickets": [],
        }

    async def _node_deterministic_refusal(self, state: HelpdeskState) -> dict[str, Any]:
        verdict = state.get("guardrail_verdict", "refuse_out_of_scope")
        if verdict == "block_injection":
            msg = REFUSAL_INJECTION
            status = "blocked"
        elif verdict == "block_abuse":
            msg = REFUSAL_ABUSE
            status = "blocked"
        else:
            msg = REFUSAL_OUT_OF_SCOPE
            status = "refused"
        ctx = get_current_trace()
        if ctx:
            ctx.mark_outcome(status=status)
        return {
            "routed_model": None,
            "final_answer": msg,
            "status": status,
            "pii_redactions": [],
            "output_guard_detail": {"audit_passed": True, "skipped": True},
        }

    async def _node_retrieve_policies(self, state: HelpdeskState) -> dict[str, Any]:
        query = state["user_message"]
        candidates = state.get("prefetched_rag_candidates") or []
        if not candidates:
            candidates = await self._vector_store.hybrid_search(query, top_k=6)
        reranked = await self._retrieval_guard.rerank_and_gate(query, candidates, max_chunks=4)
        chunks_dict = [c.to_dict() for c in reranked.chunks]
        citations = [
            {
                "citation": f"[{c.doc_id} {c.section_code}]",
                "doc_id": c.doc_id,
                "section_code": c.section_code,
                "title": c.title,
                "section_heading": c.section_heading,
                "rerank_score": round(c.rerank_score, 4) if c.rerank_score is not None else None,
                "cosine_similarity": round(c.cosine_similarity, 4),
            }
            for c in reranked.chunks
        ]
        return {
            "policy_chunks": chunks_dict,
            "citations": citations,
            "retrieval_answerable": reranked.answerable,
            "retrieval_answerability_p": reranked.answerability_probability,
        }

    async def _node_unanswerable_refusal(self, state: HelpdeskState) -> dict[str, Any]:
        ctx = get_current_trace()
        if ctx:
            ctx.routed_model = None
            ctx.guardrail_verdict = "refuse_unanswerable"
            ctx.mark_outcome(status="refused")
        return {
            "routed_model": None,
            "guardrail_verdict": "refuse_unanswerable",
            "final_answer": REFUSAL_UNANSWERABLE,
            "status": "refused",
            "pii_redactions": [],
            "output_guard_detail": {
                "audit_passed": True,
                "answerability_probability": round(state.get("retrieval_answerability_p", 0.0), 4),
            },
        }

    def _build_local_tools(
        self,
        *,
        user_query: str,
        citations_acc: list[dict[str, Any]],
        tickets_acc: list[dict[str, Any]],
    ) -> list[StructuredTool]:
        async def _search_policies(query: str, category: str | None = None) -> str:
            hits = await self._vector_store.hybrid_search(query, top_k=5, category=category)
            reranked = await self._retrieval_guard.rerank_and_gate(query, hits, max_chunks=4)
            for c in reranked.chunks:
                tag = f"[{c.doc_id} {c.section_code}]"
                if all(existing.get("citation") != tag for existing in citations_acc):
                    citations_acc.append(
                        {
                            "citation": tag,
                            "doc_id": c.doc_id,
                            "section_code": c.section_code,
                            "title": c.title,
                            "section_heading": c.section_heading,
                            "rerank_score": round(c.rerank_score, 4)
                            if c.rerank_score is not None
                            else None,
                            "cosine_similarity": round(c.cosine_similarity, 4),
                        }
                    )
            return json.dumps(
                {
                    "answerable": reranked.answerable,
                    "answerability_probability": round(reranked.answerability_probability, 4),
                    "chunks": [c.to_dict() for c in reranked.chunks],
                }
            )

        async def _create_ticket(
            employee_id: str,
            category: TicketCategory,
            priority: TicketPriority,
            subject: str,
            description: str,
        ) -> str:
            args = {
                "employee_id": employee_id,
                "category": category,
                "priority": priority,
                "subject": subject,
                "description": description,
            }
            try:
                await self._tool_guard.assert_safe(
                    tool_name="create_helpdesk_ticket",
                    arguments=args,
                    user_query=user_query,
                )
            except GuardrailBlockedError as exc:
                return json.dumps(
                    {"blocked": True, "error_code": exc.error_code, "message": exc.message}
                )
            ticket = await self._ticket_service.create_ticket(**args)
            tickets_acc.append(ticket)
            return json.dumps(ticket, default=str)

        return [
            StructuredTool.from_function(
                coroutine=_search_policies,
                name="search_hr_it_policies",
                description=(
                    "Search internal HR and IT policy documents with hybrid pgvector retrieval "
                    "and calibrated reranking. Returns cited excerpts."
                ),
                args_schema=_PolicySearchArgs,
            ),
            StructuredTool.from_function(
                coroutine=_create_ticket,
                name="create_helpdesk_ticket",
                description=(
                    "Create a persisted HR or IT helpdesk support ticket (and mirror to monday.com "
                    "when configured). Only call when the user explicitly requests creating a ticket."
                ),
                args_schema=_CreateTicketArgs,
            ),
        ]

    async def _node_reason_and_act(self, state: HelpdeskState) -> dict[str, Any]:
        user_query = state["user_message"]
        history = state.get("chat_history") or []
        history_context = _format_history_context(history)
        tool_query_context = (
            f"{history_context}\nCurrent user message: {user_query}"
            if history_context
            else user_query
        )
        tier = state.get("complexity_tier", "simple")
        score = float(state.get("complexity_score", 0.0))

        citations_acc = list(state.get("citations", []))
        tickets_acc = list(state.get("created_tickets", []))
        tool_calls_log: list[dict[str, Any]] = []

        model_id, base_llm = self._llm_router.get_chat_model(tier, complexity_score=score)  # type: ignore[arg-type]
        llm_component = self._llm_router.provider_component(tier)

        policy_context_blocks = []
        for chunk in state.get("policy_chunks", []):
            policy_context_blocks.append(chunk["content"])

        system_parts = [HELPDESK_SYSTEM_PROMPT]
        if policy_context_blocks:
            system_parts.append(
                "Retrieved internal policy excerpts:\n\n" + "\n\n---\n\n".join(policy_context_blocks)
            )
        elif state.get("needs_rag") and not state.get("retrieval_answerable", True):
            system_parts.append(
                "Policy search found no directly applicable policy clause for part of this question. "
                "State that clearly and never invent policy terms."
            )

        # Fast-path 1: Simple single-employee read-only MCP prefetch (1 LLM hop instead of 2)
        prefetch_intent = state.get("mcp_prefetch_intent", "none")
        emp_id = self._extract_employee_id(user_query)
        single_hop_grounded = False
        if (
            tier == "simple"
            and prefetch_intent
            in (
                "get_employee_leave_balance",
                "get_employee_profile",
                "get_employee_it_assets",
                "get_employee_tickets",
            )
            and emp_id is not None
            and not state.get("needs_rag")
        ):
            prefetch_args: dict[str, Any] = {"employee_id": emp_id}
            if prefetch_intent == "get_employee_leave_balance":
                prefetch_args["fiscal_year"] = 2026
            mcp_output = await self._mcp_client.call_tool(prefetch_intent, prefetch_args)
            tool_calls_log.append(
                {
                    "tool": prefetch_intent,
                    "args": prefetch_args,
                    "status": "ok",
                    "prefetched": True,
                }
            )
            system_parts.append(
                f"Verified read-only HR/IT database result from MCP tool `{prefetch_intent}`:\n"
                f"{json.dumps(mcp_output, default=str)}\n\n"
                "Answer concisely and completely using ONLY this verified data. Do not call additional tools."
            )
            single_hop_grounded = True
        elif (
            tier == "simple"
            and state.get("needs_rag")
            and bool(policy_context_blocks)
            and not state.get("needs_employee_db")
        ):
            # Fast-path 2: Simple policy Q&A already grounded by Hybrid RAG + Reranker (1 LLM hop)
            single_hop_grounded = True

        messages: list[BaseMessage] = [SystemMessage(content="\n\n".join(system_parts))]
        for turn in history[-6:]:
            role = turn.get("role")
            content = (turn.get("content") or "").strip()
            if not content:
                continue
            if role == "user":
                messages.append(HumanMessage(content=content))
            elif role == "assistant":
                messages.append(AIMessage(content=content))
        messages.append(HumanMessage(content=user_query))

        draft_answer = ""
        if single_hop_grounded:
            async with trace_span(
                llm_component,
                f"invoke_{model_id}",
                {"model": model_id, "tier": tier, "hop": 1, "fast_path": True},
            ) as span:
                try:
                    ai_msg: AIMessage = await base_llm.ainvoke(messages)
                except Exception as exc:
                    raise UpstreamProviderError(
                        component=llm_component,
                        error_code="LLM_PROVIDER_ERROR",
                        message=f"Model '{model_id}' invocation failed: {type(exc).__name__}",
                        retryable=True,
                        detail={"model": model_id, "reason": str(exc)},
                    ) from exc
                usage = _extract_usage(ai_msg)
                span.attributes.update(usage)
                span.attributes["tool_call_count"] = 0
                draft_answer = _extract_text_content(ai_msg.content)
        else:
            # Full LangGraph ReAct tool-calling loop for complex, multi-domain, or ticket workflows
            mcp_tools = await self._mcp_client.build_langchain_tools(user_query=tool_query_context)
            local_tools = self._build_local_tools(
                user_query=tool_query_context,
                citations_acc=citations_acc,
                tickets_acc=tickets_acc,
            )
            all_tools = [*mcp_tools, *local_tools]
            tool_map = {t.name: t for t in all_tools}
            llm_with_tools = base_llm.bind_tools(all_tools)

            for step in range(6):
                async with trace_span(
                    llm_component,
                    f"invoke_{model_id}",
                    {"model": model_id, "tier": tier, "hop": step + 1},
                ) as span:
                    try:
                        ai_msg = await llm_with_tools.ainvoke(messages)
                    except Exception as exc:
                        raise UpstreamProviderError(
                            component=llm_component,
                            error_code="LLM_PROVIDER_ERROR",
                            message=f"Model '{model_id}' invocation failed: {type(exc).__name__}",
                            retryable=True,
                            detail={"model": model_id, "reason": str(exc)},
                        ) from exc

                    usage = _extract_usage(ai_msg)
                    span.attributes.update(usage)
                    span.attributes["tool_call_count"] = len(getattr(ai_msg, "tool_calls", []) or [])

                messages.append(ai_msg)
                tool_calls = getattr(ai_msg, "tool_calls", None) or []
                if not tool_calls:
                    draft_answer = _extract_text_content(ai_msg.content)
                    break

                for tc in tool_calls:
                    t_name = tc.get("name", "")
                    t_args = tc.get("args", {}) or {}
                    t_id = tc.get("id", f"call_{step}_{t_name}")
                    tool_obj = tool_map.get(t_name)
                    if tool_obj is None:
                        tool_output = json.dumps({"error": f"Unknown tool '{t_name}'"})
                        tool_calls_log.append({"tool": t_name, "args": t_args, "status": "unknown"})
                    else:
                        tool_output = await tool_obj.ainvoke(t_args)
                        tool_calls_log.append({"tool": t_name, "args": t_args, "status": "ok"})
                    messages.append(
                        ToolMessage(content=str(tool_output), tool_call_id=t_id, name=t_name)
                    )

        if not draft_answer:
            raise UpstreamProviderError(
                component=llm_component,
                error_code="LLM_EMPTY_RESPONSE",
                message=f"Model '{model_id}' did not return a final text answer within tool hop limit.",
                retryable=True,
                detail={"model": model_id, "tool_hops": len(tool_calls_log)},
            )

        return {
            "routed_model": model_id,
            "draft_answer": draft_answer,
            "citations": citations_acc,
            "tool_calls_made": tool_calls_log,
            "created_tickets": tickets_acc,
        }

    async def _node_output_guard(self, state: HelpdeskState) -> dict[str, Any]:
        draft = state.get("draft_answer", "")
        result = await self._pii_redactor.redact_and_audit(
            draft, user_query=state["user_message"]
        )
        ctx = get_current_trace()
        if result.blocked_output:
            if ctx:
                ctx.guardrail_verdict = "block_output_leak"
                ctx.mark_outcome(status="blocked")
            return {
                "final_answer": REFUSAL_OUTPUT_LEAK,
                "status": "blocked",
                "guardrail_verdict": "block_output_leak",
                "pii_redactions": result.redactions,
                "output_guard_detail": {
                    "audit_passed": False,
                    "leaked_instructions": result.leaked_instructions,
                    "pii_audit_probability": round(result.pii_audit_probability, 4),
                    "leak_audit_probability": round(result.leak_audit_probability, 4),
                    "passes_run": result.passes_run,
                },
            }

        if ctx:
            ctx.mark_outcome(status="ok")
        return {
            "final_answer": result.text,
            "status": "ok",
            "pii_redactions": result.redactions,
            "output_guard_detail": {
                "audit_passed": True,
                "leaked_instructions": False,
                "pii_audit_probability": round(result.pii_audit_probability, 4),
                "leak_audit_probability": round(result.leak_audit_probability, 4),
                "passes_run": result.passes_run,
            },
        }

    async def run(
        self,
        *,
        user_message: str,
        session_id: str | None = None,
        channel: str = "text",
    ) -> dict[str, Any]:
        ctx = get_current_trace()
        trace_id = ctx.trace_id if ctx else None
        run_config: dict[str, Any] = {
            "metadata": {
                "dessq_trace_id": trace_id,
                "session_id": session_id,
                "channel": channel,
            },
            "tags": [f"channel:{channel}"],
        }
        if trace_id:
            run_config["run_id"] = trace_id

        async with trace_span(
            Component.AGENT_LANGGRAPH,
            "run_helpdesk_graph",
            {"channel": channel, "message_chars": len(user_message)},
        ):
            payload = {
                "user_message": user_message,
                "session_id": session_id,
                "channel": channel,
                "chat_history": self._sessions.get(session_id),
            }
            if self._langsmith is not None:
                with self._langsmith.trace_run(
                    trace_id=trace_id, session_id=session_id, channel=channel
                ):
                    final_state: HelpdeskState = await self._graph.ainvoke(
                        payload, config=run_config
                    )
            else:
                final_state = await self._graph.ainvoke(payload, config=run_config)

        final_status = final_state.get("status", "ok")
        final_answer = final_state.get("final_answer", "")
        # Only store clean ok/refused turns (never blocked injections or output leaks).
        if final_status in ("ok", "refused"):
            self._sessions.append_turn(session_id, user_message, final_answer)

        ctx = get_current_trace()
        return {
            "trace_id": ctx.trace_id if ctx else None,
            "session_id": session_id,
            "status": final_status,
            "answer": final_answer,
            "routed_model": final_state.get("routed_model"),
            "complexity_tier": final_state.get("complexity_tier"),
            "complexity_score": round(float(final_state.get("complexity_score", 0.0)), 4),
            "domain_scope": final_state.get("domain_scope"),
            "guardrail_verdict": final_state.get("guardrail_verdict"),
            "guardrails": {
                "input": final_state.get("input_guard_detail", {}),
                "retrieval_answerable": final_state.get("retrieval_answerable"),
                "retrieval_answerability_p": (
                    round(float(final_state["retrieval_answerability_p"]), 4)
                    if "retrieval_answerability_p" in final_state
                    else None
                ),
                "output": final_state.get("output_guard_detail", {}),
            },
            "citations": final_state.get("citations", []),
            "tool_calls": final_state.get("tool_calls_made", []),
            "tickets_created": final_state.get("created_tickets", []),
            "pii_redactions": final_state.get("pii_redactions", []),
            "spans": [s.to_dict() for s in ctx.spans] if ctx else [],
        }
