"""Helpdesk ticket persistence in PostgreSQL with optional monday.com GraphQL sync."""

from __future__ import annotations

from typing import Any, Literal

import httpx
from psycopg_pool import AsyncConnectionPool

from dessq.config import Settings
from dessq.errors import Component, DatabaseError, UpstreamProviderError
from dessq.observability.logging import get_logger
from dessq.observability.tracing import get_current_trace_id, sql_trace_comment, trace_span

logger = get_logger("dessq.tickets")

TicketCategory = Literal["HR", "IT"]
TicketPriority = Literal["LOW", "MEDIUM", "HIGH", "URGENT"]


class TicketService:
    """Persists HR/IT tickets locally and optionally mirrors them to monday.com."""

    def __init__(self, pool: AsyncConnectionPool, settings: Settings) -> None:
        self._pool = pool
        self._settings = settings

    async def _sync_monday(
        self,
        *,
        ticket_id: str,
        subject: str,
        category: str,
        priority: str,
        employee_id: str,
    ) -> str | None:
        if not self._settings.monday_enabled:
            return None
        api_key = self._settings.monday_api_key.get_secret_value().strip()
        board_id = int(self._settings.monday_board_id.strip())
        item_name = f"[{ticket_id}] [{category}/{priority}] ({employee_id}) {subject}"
        mutation = """
        mutation ($board_id: ID!, $item_name: String!) {
            create_item(board_id: $board_id, item_name: $item_name) { id }
        }
        """
        async with trace_span(
            Component.TICKET_MONDAY,
            "create_item",
            {"ticket_id": ticket_id, "board_id": board_id},
        ) as span:
            async with httpx.AsyncClient(timeout=15.0) as client:
                try:
                    resp = await client.post(
                        self._settings.monday_api_url,
                        headers={
                            "Authorization": api_key,
                            "Content-Type": "application/json",
                        },
                        json={
                            "query": mutation,
                            "variables": {"board_id": board_id, "item_name": item_name},
                        },
                    )
                except httpx.HTTPError as exc:
                    raise UpstreamProviderError(
                        component=Component.TICKET_MONDAY,
                        error_code="MONDAY_NETWORK_ERROR",
                        message=f"monday.com sync failed: {type(exc).__name__}",
                        retryable=True,
                    ) from exc

                span.upstream_status = resp.status_code
                if resp.status_code >= 400:
                    raise UpstreamProviderError(
                        component=Component.TICKET_MONDAY,
                        error_code=f"MONDAY_HTTP_{resp.status_code}",
                        message=f"monday.com returned HTTP {resp.status_code}",
                        upstream_status=resp.status_code,
                    )
                body = resp.json()
                if body.get("errors"):
                    raise UpstreamProviderError(
                        component=Component.TICKET_MONDAY,
                        error_code="MONDAY_GRAPHQL_ERROR",
                        message=str(body["errors"][0].get("message", "monday.com GraphQL error")),
                        upstream_status=resp.status_code,
                    )
                item_id = body.get("data", {}).get("create_item", {}).get("id")
                span.attributes["external_item_id"] = item_id
                return str(item_id) if item_id else None

    async def create_ticket(
        self,
        *,
        employee_id: str,
        category: TicketCategory,
        priority: TicketPriority,
        subject: str,
        description: str,
    ) -> dict[str, Any]:
        emp_id = employee_id.strip().upper()
        cat = category.upper()
        prio = priority.upper()
        trace_id = get_current_trace_id()

        async with trace_span(
            Component.TICKET_SERVICE,
            "create_ticket",
            {"employee_id": emp_id, "category": cat, "priority": prio},
        ) as span:
            try:
                async with self._pool.connection() as conn:
                    async with conn.transaction():
                        seq_cur = await conn.execute(
                            sql_trace_comment() + "SELECT nextval('hr_it.ticket_number_seq')"
                        )
                        seq_row = await seq_cur.fetchone()
                        ticket_num = int(seq_row[0])
                        ticket_id = f"DSQ-2026-{ticket_num}"

                        cur = await conn.execute(
                            sql_trace_comment()
                            + """
                            INSERT INTO hr_it.tickets (
                                ticket_id, employee_id, category, priority,
                                subject, description, status, external_provider, trace_id
                            ) VALUES (%s, %s, %s, %s, %s, %s, 'OPEN', 'local_postgres', %s)
                            RETURNING ticket_id, employee_id, category, priority, subject,
                                      description, status, external_provider, external_item_id,
                                      trace_id::text, created_at
                            """,
                            (ticket_id, emp_id, cat, prio, subject.strip(), description.strip(), trace_id),
                        )
                        row = await cur.fetchone()
                        cols = [d.name for d in cur.description]
            except Exception as exc:
                raise DatabaseError(
                    component=Component.TICKET_SERVICE,
                    error_code="TICKET_INSERT_FAILED",
                    message=f"Failed to create ticket for {emp_id}: {type(exc).__name__}",
                    detail={"reason": str(exc)},
                ) from exc

            ticket = dict(zip(cols, row, strict=True))
            ticket["created_at"] = ticket["created_at"].isoformat()

            # Optional external sync — local ticket remains authoritative even if monday fails
            if self._settings.monday_enabled:
                try:
                    ext_id = await self._sync_monday(
                        ticket_id=ticket["ticket_id"],
                        subject=ticket["subject"],
                        category=cat,
                        priority=prio,
                        employee_id=emp_id,
                    )
                    if ext_id:
                        async with self._pool.connection() as conn:
                            await conn.execute(
                                sql_trace_comment()
                                + "UPDATE hr_it.tickets SET external_provider = 'monday.com', external_item_id = %s WHERE ticket_id = %s",
                                (ext_id, ticket["ticket_id"]),
                            )
                        ticket["external_provider"] = "monday.com"
                        ticket["external_item_id"] = ext_id
                except UpstreamProviderError as exc:
                    logger.warning(
                        "monday_sync_failed_local_ticket_kept",
                        component=Component.TICKET_MONDAY.value,
                        ticket_id=ticket["ticket_id"],
                        error_code=exc.error_code,
                        message=exc.message,
                    )
                    ticket["sync_warning"] = exc.message

            span.attributes["ticket_id"] = ticket["ticket_id"]
            span.attributes["external_provider"] = ticket["external_provider"]
            return ticket

    async def list_tickets(self, *, employee_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        params: list[Any] = []
        where_sql = ""
        if employee_id:
            where_sql = "WHERE employee_id = %s"
            params.append(employee_id.strip().upper())
        params.append(max(1, min(limit, 200)))
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                sql_trace_comment()
                + f"""
                SELECT ticket_id, employee_id, category, priority, subject, description,
                       status, external_provider, external_item_id, trace_id::text,
                       created_at, updated_at
                FROM hr_it.tickets
                {where_sql}
                ORDER BY created_at DESC
                LIMIT %s
                """,
                params,
            )
            rows = await cur.fetchall()
            cols = [d.name for d in cur.description]
        items = []
        for row in rows:
            d = dict(zip(cols, row, strict=True))
            for k in ("created_at", "updated_at"):
                if d.get(k) is not None:
                    d[k] = d[k].isoformat()
            items.append(d)
        return items

    async def get_ticket(self, ticket_id: str) -> dict[str, Any] | None:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                sql_trace_comment()
                + """
                SELECT ticket_id, employee_id, category, priority, subject, description,
                       status, external_provider, external_item_id, trace_id::text,
                       created_at, updated_at
                FROM hr_it.tickets
                WHERE ticket_id = %s
                """,
                (ticket_id.strip().upper(),),
            )
            row = await cur.fetchone()
            if not row:
                return None
            cols = [d.name for d in cur.description]
            d = dict(zip(cols, row, strict=True))
            for k in ("created_at", "updated_at"):
                if d.get(k) is not None:
                    d[k] = d[k].isoformat()
            return d
