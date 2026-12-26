"""Causal trace context, async span instrumentation, and Postgres trace persistence."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import structlog

from dessq.errors import Component, DessqError
from dessq.observability.logging import get_logger

logger = get_logger("dessq.tracing")


@dataclass
class SpanRecord:
    span_id: str
    trace_id: str
    parent_span_id: str | None
    component: str
    operation: str
    status: str
    duration_ms: float
    started_at: datetime
    ended_at: datetime
    error_code: str | None = None
    root_cause: str | None = None
    upstream_status: int | None = None
    upstream_request_id: str | None = None
    attributes: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "span_id": self.span_id,
            "trace_id": self.trace_id,
            "parent_span_id": self.parent_span_id,
            "component": self.component,
            "operation": self.operation,
            "status": self.status,
            "duration_ms": round(self.duration_ms, 2),
            "error_code": self.error_code,
            "root_cause": self.root_cause,
            "upstream_status": self.upstream_status,
            "upstream_request_id": self.upstream_request_id,
            "attributes": self.attributes,
            "started_at": self.started_at.isoformat(),
            "ended_at": self.ended_at.isoformat(),
        }


@dataclass
class TraceContext:
    trace_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    session_id: str | None = None
    channel: str = "text"
    query_preview: str | None = None
    routed_model: str | None = None
    complexity_tier: str | None = None
    guardrail_verdict: str | None = None
    status: str = "ok"
    failed_component: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None
    _start_perf: float = field(default_factory=time.perf_counter)
    span_stack: list[str] = field(default_factory=list)
    spans: list[SpanRecord] = field(default_factory=list)

    @property
    def current_span_id(self) -> str | None:
        return self.span_stack[-1] if self.span_stack else None

    @property
    def total_duration_ms(self) -> float:
        return (time.perf_counter() - self._start_perf) * 1000.0

    def mark_outcome(
        self,
        *,
        status: str,
        failed_component: str | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> None:
        self.status = status
        if failed_component is not None:
            self.failed_component = failed_component
        if error_code is not None:
            self.error_code = error_code
        if error_message is not None:
            self.error_message = error_message


_ACTIVE_TRACE: ContextVar[TraceContext | None] = ContextVar("dessq_active_trace", default=None)


def get_current_trace() -> TraceContext | None:
    return _ACTIVE_TRACE.get()


def get_current_trace_id() -> str | None:
    ctx = _ACTIVE_TRACE.get()
    return ctx.trace_id if ctx else None


@asynccontextmanager
async def trace_scope(
    *,
    channel: str = "text",
    session_id: str | None = None,
    trace_id: str | None = None,
    query_preview: str | None = None,
) -> AsyncIterator[TraceContext]:
    """Establish a request-scoped TraceContext propagated across async tasks."""
    valid_trace_id = trace_id or str(uuid.uuid4())
    try:
        uuid.UUID(valid_trace_id)
    except ValueError:
        valid_trace_id = str(uuid.uuid4())

    ctx = TraceContext(
        trace_id=valid_trace_id,
        session_id=session_id,
        channel=channel,
        query_preview=(query_preview[:180] if query_preview else None),
    )
    token = _ACTIVE_TRACE.set(ctx)
    structlog.contextvars.bind_contextvars(
        trace_id=ctx.trace_id,
        session_id=ctx.session_id,
        channel=ctx.channel,
    )
    try:
        yield ctx
    finally:
        ctx.completed_at = datetime.now(UTC)
        _ACTIVE_TRACE.reset(token)
        structlog.contextvars.unbind_contextvars("trace_id", "session_id", "channel")


@dataclass
class ActiveSpan:
    """Mutable handle allowing code inside a span to attach measured attributes."""

    span_id: str
    attributes: dict[str, Any]
    status: str = "ok"
    error_code: str | None = None
    root_cause: str | None = None
    upstream_status: int | None = None
    upstream_request_id: str | None = None


@asynccontextmanager
async def trace_span(
    component: Component | str,
    operation: str,
    attributes: dict[str, Any] | None = None,
) -> AsyncIterator[ActiveSpan]:
    """Record a timed causal span linked to the active TraceContext."""
    comp_val = component.value if isinstance(component, Component) else str(component)
    ctx = _ACTIVE_TRACE.get()
    span_id = str(uuid.uuid4())
    parent_span_id = ctx.current_span_id if ctx else None
    started_at = datetime.now(UTC)
    t0 = time.perf_counter()

    handle = ActiveSpan(span_id=span_id, attributes=dict(attributes or {}))
    if ctx:
        ctx.span_stack.append(span_id)

    try:
        yield handle
    except DessqError as exc:
        if exc.trace_id is None and ctx:
            exc.trace_id = ctx.trace_id
        handle.status = "blocked" if exc.http_status == 403 else "error"
        handle.error_code = exc.error_code
        handle.root_cause = exc.message
        handle.upstream_status = exc.upstream_status
        handle.upstream_request_id = exc.upstream_request_id
        if ctx and ctx.failed_component is None:
            ctx.mark_outcome(
                status=handle.status,
                failed_component=exc.component.value,
                error_code=exc.error_code,
                error_message=exc.message,
            )
        raise
    except Exception as exc:
        handle.status = "error"
        handle.error_code = type(exc).__name__
        handle.root_cause = str(exc)
        if ctx and ctx.failed_component is None:
            ctx.mark_outcome(
                status="error",
                failed_component=comp_val,
                error_code=type(exc).__name__,
                error_message=str(exc),
            )
        raise
    finally:
        ended_at = datetime.now(UTC)
        duration_ms = (time.perf_counter() - t0) * 1000.0
        if ctx:
            if ctx.span_stack and ctx.span_stack[-1] == span_id:
                ctx.span_stack.pop()
            record = SpanRecord(
                span_id=span_id,
                trace_id=ctx.trace_id,
                parent_span_id=parent_span_id,
                component=comp_val,
                operation=operation,
                status=handle.status,
                duration_ms=duration_ms,
                started_at=started_at,
                ended_at=ended_at,
                error_code=handle.error_code,
                root_cause=handle.root_cause,
                upstream_status=handle.upstream_status,
                upstream_request_id=handle.upstream_request_id,
                attributes=handle.attributes,
            )
            ctx.spans.append(record)

        log_fn = logger.info if handle.status in ("ok", "blocked", "refused") else logger.error
        log_fn(
            "span_completed",
            component=comp_val,
            operation=operation,
            span_id=span_id,
            parent_span_id=parent_span_id,
            status=handle.status,
            duration_ms=round(duration_ms, 2),
            error_code=handle.error_code,
            root_cause=handle.root_cause,
            upstream_status=handle.upstream_status,
            upstream_request_id=handle.upstream_request_id,
            attributes=handle.attributes,
        )


def sql_trace_comment() -> str:
    """Return a safe SQL comment embedding the active trace/span IDs."""
    ctx = _ACTIVE_TRACE.get()
    if not ctx:
        return ""
    span = ctx.current_span_id or "none"
    return f"/* trace_id={ctx.trace_id} span_id={span} */ "


class TraceRepository:
    """Persists and queries full trace waterfalls in observability.* tables."""

    def __init__(self, pool: Any, d1_mirror: Any = None) -> None:
        self._pool = pool
        self._d1_mirror = d1_mirror

    async def start_trace(self, ctx: TraceContext) -> None:
        """Insert initial in_progress trace row so child FKs (e.g. voice_recordings) succeed."""
        try:
            async with self._pool.connection() as conn:
                await conn.execute(
                    """
                    INSERT INTO observability.traces (
                        trace_id, session_id, channel, status, query_preview, created_at
                    ) VALUES (%s, %s, %s, 'in_progress', %s, %s)
                    ON CONFLICT (trace_id) DO NOTHING
                    """,
                    (
                        ctx.trace_id,
                        ctx.session_id,
                        ctx.channel,
                        ctx.query_preview,
                        ctx.started_at,
                    ),
                )
        except Exception as exc:
            logger.error(
                "trace_start_persistence_failed",
                component=Component.DB_POSTGRES.value,
                trace_id=ctx.trace_id,
                error=str(exc),
            )

    async def save_trace(self, ctx: TraceContext) -> None:
        completed_at = ctx.completed_at or datetime.now(UTC)
        total_ms = round(ctx.total_duration_ms, 2)
        try:
            async with self._pool.connection() as conn:
                async with conn.transaction():
                    await conn.execute(
                        """
                        INSERT INTO observability.traces (
                            trace_id, session_id, channel, status, query_preview,
                            routed_model, complexity_tier, guardrail_verdict,
                            total_duration_ms, failed_component, error_code,
                            error_message, metadata, created_at, completed_at
                        ) VALUES (
                            %s, %s, %s, %s, %s,
                            %s, %s, %s,
                            %s, %s, %s,
                            %s, %s::jsonb, %s, %s
                        )
                        ON CONFLICT (trace_id) DO UPDATE SET
                            status = EXCLUDED.status,
                            routed_model = EXCLUDED.routed_model,
                            complexity_tier = EXCLUDED.complexity_tier,
                            guardrail_verdict = EXCLUDED.guardrail_verdict,
                            total_duration_ms = EXCLUDED.total_duration_ms,
                            failed_component = EXCLUDED.failed_component,
                            error_code = EXCLUDED.error_code,
                            error_message = EXCLUDED.error_message,
                            metadata = EXCLUDED.metadata,
                            completed_at = EXCLUDED.completed_at
                        """,
                        (
                            ctx.trace_id,
                            ctx.session_id,
                            ctx.channel,
                            ctx.status,
                            ctx.query_preview,
                            ctx.routed_model,
                            ctx.complexity_tier,
                            ctx.guardrail_verdict,
                            total_ms,
                            ctx.failed_component,
                            ctx.error_code,
                            ctx.error_message,
                            json.dumps(ctx.metadata, default=str),
                            ctx.started_at,
                            completed_at,
                        ),
                    )
                    for span in ctx.spans:
                        await conn.execute(
                            """
                            INSERT INTO observability.spans (
                                span_id, trace_id, parent_span_id, component,
                                operation, status, duration_ms, error_code,
                                root_cause, upstream_status, upstream_request_id,
                                attributes, started_at, ended_at
                            ) VALUES (
                                %s, %s, %s, %s,
                                %s, %s, %s, %s,
                                %s, %s, %s,
                                %s::jsonb, %s, %s
                            )
                            ON CONFLICT (span_id) DO NOTHING
                            """,
                            (
                                span.span_id,
                                span.trace_id,
                                span.parent_span_id,
                                span.component,
                                span.operation,
                                span.status,
                                round(span.duration_ms, 2),
                                span.error_code,
                                span.root_cause,
                                span.upstream_status,
                                span.upstream_request_id,
                                json.dumps(span.attributes, default=str),
                                span.started_at,
                                span.ended_at,
                            ),
                        )
        except Exception as exc:
            # Never mask the original request error if telemetry persistence fails,
            # but log loudly with exact component attribution.
            logger.error(
                "trace_persistence_failed",
                component=Component.DB_POSTGRES.value,
                trace_id=ctx.trace_id,
                error=str(exc),
            )
        if self._d1_mirror is not None and self._d1_mirror.enabled:
            self._d1_mirror.enqueue_trace(ctx)

    async def list_traces(
        self,
        *,
        limit: int = 50,
        status: str | None = None,
        failed_component: str | None = None,
        channel: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if status:
            clauses.append("status = %s")
            params.append(status)
        if failed_component:
            clauses.append("failed_component = %s")
            params.append(failed_component)
        if channel:
            clauses.append("channel = %s")
            params.append(channel)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(limit, 200)))

        async with self._pool.connection() as conn:
            cur = await conn.execute(
                f"""
                SELECT trace_id::text, session_id, channel, status, query_preview,
                       routed_model, complexity_tier, guardrail_verdict,
                       total_duration_ms, failed_component, error_code,
                       error_message, metadata, created_at, completed_at
                FROM observability.traces
                {where_sql}
                ORDER BY created_at DESC
                LIMIT %s
                """,
                params,
            )
            rows = await cur.fetchall()
            cols = [d.name for d in cur.description]
        results = []
        for row in rows:
            item = dict(zip(cols, row, strict=True))
            for dt_key in ("created_at", "completed_at"):
                if item.get(dt_key) is not None:
                    item[dt_key] = item[dt_key].isoformat()
            results.append(item)
        return results

    async def get_trace_detail(self, trace_id: str) -> dict[str, Any] | None:
        try:
            uuid.UUID(trace_id)
        except ValueError:
            return None

        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT trace_id::text, session_id, channel, status, query_preview,
                       routed_model, complexity_tier, guardrail_verdict,
                       total_duration_ms, failed_component, error_code,
                       error_message, metadata, created_at, completed_at
                FROM observability.traces
                WHERE trace_id = %s
                """,
                (trace_id,),
            )
            trace_row = await cur.fetchone()
            if not trace_row:
                return None
            trace_cols = [d.name for d in cur.description]
            trace_dict = dict(zip(trace_cols, trace_row, strict=True))
            for dt_key in ("created_at", "completed_at"):
                if trace_dict.get(dt_key) is not None:
                    trace_dict[dt_key] = trace_dict[dt_key].isoformat()

            scur = await conn.execute(
                """
                SELECT span_id::text, trace_id::text, parent_span_id::text,
                       component, operation, status, duration_ms, error_code,
                       root_cause, upstream_status, upstream_request_id,
                       attributes, started_at, ended_at
                FROM observability.spans
                WHERE trace_id = %s
                ORDER BY started_at ASC
                """,
                (trace_id,),
            )
            span_rows = await scur.fetchall()
            span_cols = [d.name for d in scur.description]
            spans = []
            for srow in span_rows:
                sdict = dict(zip(span_cols, srow, strict=True))
                for dt_key in ("started_at", "ended_at"):
                    if sdict.get(dt_key) is not None:
                        sdict[dt_key] = sdict[dt_key].isoformat()
                spans.append(sdict)
            trace_dict["spans"] = spans
            return trace_dict
