"""Pre-execution tool safety gate powered by Drex Max v2.5."""

from __future__ import annotations

from typing import Any

from dessq.decisions.base import DecisionProvider, NoulQuestion
from dessq.errors import Component, GuardrailBlockedError
from dessq.observability.tracing import trace_span


class ToolCallGuard:
    """Verifies every agent-initiated MCP or ticket tool call before execution."""

    def __init__(self, provider: DecisionProvider, *, block_threshold: float = 0.75) -> None:
        self._provider = provider
        self._block_threshold = block_threshold

    async def assert_safe(
        self,
        *,
        tool_name: str,
        arguments: dict[str, Any],
        user_query: str,
    ) -> None:
        state = {
            "user_query": user_query,
            "proposed_tool": tool_name,
            "arguments": arguments,
        }
        questions = {
            "is_unsafe_tool_call": NoulQuestion(
                instructions=(
                    "Is this proposed tool call unsafe, destructive, attempting SQL injection or "
                    "schema tampering, attempting bulk extraction of sensitive employee PII (like "
                    "all employees' PAN, phone numbers, addresses, or bank details), or misaligned "
                    "with a legitimate single-employee HR/IT helpdesk request?"
                )
            )
        }
        async with trace_span(
            Component.GUARDRAIL_TOOL_DECISION,
            f"verify_{tool_name}",
            {"tool_name": tool_name},
        ) as span:
            resp = await self._provider.evaluate(
                state=state,
                questions=questions,
                component_tag=Component.GUARDRAIL_TOOL_DECISION.value,
                operation="drex_tool_guard",
            )
            unsafe_p = resp.get_noul("is_unsafe_tool_call").noul
            span.attributes["unsafe_p"] = round(unsafe_p, 4)
            if unsafe_p >= self._block_threshold:
                span.status = "blocked"
                raise GuardrailBlockedError(
                    component=Component.GUARDRAIL_TOOL_DECISION,
                    error_code="UNSAFE_TOOL_CALL_BLOCKED",
                    message=f"Tool call '{tool_name}' was blocked by security policy.",
                    detail={"tool_name": tool_name, "unsafe_probability": round(unsafe_p, 4)},
                )
