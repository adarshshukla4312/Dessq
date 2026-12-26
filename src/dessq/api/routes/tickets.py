"""Helpdesk ticket listing and detail routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

router = APIRouter(prefix="/api/v1/tickets", tags=["tickets"])


@router.get("")
async def list_tickets(
    request: Request,
    employee_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    items = await request.app.state.ticket_service.list_tickets(
        employee_id=employee_id, limit=limit
    )
    return {"count": len(items), "tickets": items}


@router.get("/{ticket_id}")
async def get_ticket(request: Request, ticket_id: str) -> dict[str, Any]:
    item = await request.app.state.ticket_service.get_ticket(ticket_id)
    if not item:
        raise HTTPException(status_code=404, detail="Ticket not found")
    return item
