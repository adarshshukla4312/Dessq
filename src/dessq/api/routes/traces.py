"""Observability trace listing and waterfall detail routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

router = APIRouter(prefix="/api/v1/traces", tags=["observability"])


@router.get("")
async def list_traces(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    status: str | None = Query(default=None),
    failed_component: str | None = Query(default=None),
    channel: str | None = Query(default=None),
) -> dict[str, Any]:
    items = await request.app.state.trace_repo.list_traces(
        limit=limit,
        status=status,
        failed_component=failed_component,
        channel=channel,
    )
    return {"count": len(items), "traces": items}


@router.get("/{trace_id}")
async def get_trace(request: Request, trace_id: str) -> dict[str, Any]:
    detail = await request.app.state.trace_repo.get_trace_detail(trace_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Trace not found")
    return detail
