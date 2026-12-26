"""POST /api/v1/chat endpoint executing the guardrailed LangGraph helpdesk agent."""

from __future__ import annotations

from fastapi import APIRouter, Request

from dessq.api.schemas import ChatRequest, ChatResponse
from dessq.errors import Component
from dessq.observability.tracing import trace_scope, trace_span

router = APIRouter(prefix="/api/v1", tags=["chat"])


@router.post("/chat", response_model=ChatResponse)
async def chat(request: Request, payload: ChatRequest) -> ChatResponse:
    state = request.app.state
    incoming_trace_id = request.headers.get("X-Trace-Id")
    async with trace_scope(
        channel="text",
        session_id=payload.session_id,
        trace_id=incoming_trace_id,
        query_preview=payload.message,
    ) as ctx:
        await state.trace_repo.start_trace(ctx)
        try:
            async with trace_span(Component.API_GATEWAY, "POST /api/v1/chat"):
                result = await state.agent.run(
                    user_message=payload.message,
                    session_id=payload.session_id,
                    channel="text",
                )
            return ChatResponse(**result)
        finally:
            await state.trace_repo.save_trace(ctx)
