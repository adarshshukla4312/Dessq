"""Standalone Read-Only FastMCP 4.2 Server for Dessq HR/IT PostgreSQL Data.

Runs over Streamable HTTP in stateless mode so it can scale horizontally behind
any load balancer. Connects exclusively via the least-privilege `dessq_mcp_ro`
PostgreSQL role, which enforces read-only transactions and schema isolation at
the database engine level.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

import psycopg
from fastmcp import FastMCP
from psycopg_pool import AsyncConnectionPool
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from dessq.observability.logging import configure_logging, get_logger

_MCP_TRACE_ID: ContextVar[str] = ContextVar("mcp_trace_id", default="none")
_MCP_PARENT_SPAN_ID: ContextVar[str] = ContextVar("mcp_parent_span_id", default="none")

configure_logging(
    service_name="dessq-mcp-postgres",
    log_level=os.getenv("LOG_LEVEL", "INFO"),
    log_dir=Path(os.getenv("LOG_DIR", "./logs")),
    log_filename="mcp.jsonl",
)
logger = get_logger("dessq.mcp.server")

_DATABASE_URL = os.getenv(
    "MCP_DATABASE_URL",
    "postgresql://dessq_mcp_ro:dessq_mcp_ro_dev@localhost:5432/dessq",
)

_POOL: AsyncConnectionPool | None = None


async def _get_pool() -> AsyncConnectionPool:
    global _POOL
    if _POOL is None:
        _POOL = AsyncConnectionPool(
            conninfo=_DATABASE_URL,
            min_size=1,
            max_size=6,
            open=False,
            kwargs={"autocommit": True},
        )
        await _POOL.open(wait=True, timeout=15.0)
    return _POOL


def _trace_comment() -> str:
    return f"/* trace_id={_MCP_TRACE_ID.get()} parent_span={_MCP_PARENT_SPAN_ID.get()} */ "


async def _run_readonly_select(sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    pool = await _get_pool()
    tagged = _trace_comment() + sql
    async with pool.connection() as conn:
        async with conn.transaction():
            await conn.execute("SET TRANSACTION READ ONLY")
            cur = await conn.execute(tagged, params)
            if cur.description is None:
                return []
            cols = [d.name for d in cur.description]
            rows = await cur.fetchmany(50)
            result: list[dict[str, Any]] = []
            for row in rows:
                item: dict[str, Any] = {}
                for col, val in zip(cols, row, strict=True):
                    if hasattr(val, "isoformat"):
                        item[col] = val.isoformat()
                    else:
                        item[col] = val
                result.append(item)
            return result


class TraceHeaderMiddleware:
    """Propagates X-Trace-Id and X-Parent-Span-Id from the MCP client into logs and SQL."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin1").lower(): v.decode("latin1") for k, v in scope.get("headers", [])}
        t_tok = _MCP_TRACE_ID.set(headers.get("x-trace-id", "none"))
        p_tok = _MCP_PARENT_SPAN_ID.set(headers.get("x-parent-span-id", "none"))
        try:
            await self.app(scope, receive, send)
        finally:
            _MCP_TRACE_ID.reset(t_tok)
            _MCP_PARENT_SPAN_ID.reset(p_tok)


@asynccontextmanager
async def _server_lifespan(_server: FastMCP) -> AsyncIterator[dict[str, Any]]:
    pool = await _get_pool()
    logger.info("mcp_postgres_started", role="dessq_mcp_ro")
    try:
        yield {"pool": pool}
    finally:
        if _POOL is not None:
            await _POOL.close()
        logger.info("mcp_postgres_stopped")


mcp = FastMCP(
    name="dessq-hr-it-postgres",
    instructions=(
        "Read-only enterprise HR & IT PostgreSQL data server. Provides employee leave balances, "
        "employee profiles, assigned IT hardware assets, helpdesk tickets, and department directory "
        "lookups strictly scoped to the hr_it schema."
    ),
    lifespan=_server_lifespan,
)


@mcp.custom_route("/health", methods=["GET"])
async def health_check(_request: Request) -> JSONResponse:
    try:
        rows = await _run_readonly_select("SELECT current_user AS db_role, current_setting('default_transaction_read_only') AS ro")
        return JSONResponse({"status": "healthy", "service": "mcp-postgres", "db": rows[0] if rows else {}})
    except Exception as exc:
        logger.error("mcp_health_failed", error=str(exc))
        return JSONResponse({"status": "unhealthy", "service": "mcp-postgres", "error": str(exc)}, status_code=503)


@mcp.resource("postgres://hr_it/schema")
async def get_hr_it_schema() -> str:
    """Return live column metadata for tables accessible in the hr_it schema."""
    rows = await _run_readonly_select(
        """
        SELECT table_name, column_name, data_type, is_nullable
        FROM information_schema.columns
        WHERE table_schema = 'hr_it'
        ORDER BY table_name, ordinal_position
        """
    )
    grouped: dict[str, list[str]] = {}
    for r in rows:
        grouped.setdefault(r["table_name"], []).append(
            f"  - {r['column_name']} ({r['data_type']}{', nullable' if r['is_nullable'] == 'YES' else ''})"
        )
    lines = ["Schema: hr_it (READ ONLY)"]
    for tbl, cols in grouped.items():
        lines.append(f"\nTable hr_it.{tbl}:")
        lines.extend(cols)
    return "\n".join(lines)


@mcp.tool
async def get_employee_leave_balance(employee_id: str, fiscal_year: int = 2026) -> dict[str, Any]:
    """Fetch an employee's leave balance breakdown (annual, sick, casual, comp-off, total remaining)."""
    emp_id = employee_id.strip().upper()
    logger.info("mcp_tool_call", tool="get_employee_leave_balance", employee_id=emp_id, fiscal_year=fiscal_year, trace_id=_MCP_TRACE_ID.get())
    rows = await _run_readonly_select(
        """
        SELECT e.employee_id, e.full_name, e.department, e.location,
               l.fiscal_year,
               l.annual_total, l.annual_used, l.annual_remaining,
               l.sick_total, l.sick_used, l.sick_remaining,
               l.casual_total, l.casual_used, l.casual_remaining,
               l.comp_off_balance, l.total_remaining, l.updated_at
        FROM hr_it.leave_balances l
        JOIN hr_it.employees e ON e.employee_id = l.employee_id
        WHERE e.employee_id = %s AND l.fiscal_year = %s
        """,
        (emp_id, fiscal_year),
    )
    if not rows:
        return {"found": False, "employee_id": emp_id, "fiscal_year": fiscal_year}
    return {"found": True, **rows[0]}


@mcp.tool
async def get_employee_profile(employee_id: str) -> dict[str, Any]:
    """Fetch an employee's HR directory profile and contact details (output is PII-redacted upstream)."""
    emp_id = employee_id.strip().upper()
    logger.info("mcp_tool_call", tool="get_employee_profile", employee_id=emp_id, trace_id=_MCP_TRACE_ID.get())
    rows = await _run_readonly_select(
        """
        SELECT employee_id, full_name, department, role_title, location, manager_id,
               hire_date, employment_status, work_email, personal_email,
               phone_number, home_address, gov_id_pan, bank_account_last4
        FROM hr_it.employees
        WHERE employee_id = %s
        """,
        (emp_id,),
    )
    if not rows:
        return {"found": False, "employee_id": emp_id}
    return {"found": True, **rows[0]}


@mcp.tool
async def get_employee_it_assets(employee_id: str) -> dict[str, Any]:
    """List IT hardware assets (laptops, monitors, security keys) and warranty status for an employee."""
    emp_id = employee_id.strip().upper()
    logger.info("mcp_tool_call", tool="get_employee_it_assets", employee_id=emp_id, trace_id=_MCP_TRACE_ID.get())
    rows = await _run_readonly_select(
        """
        SELECT asset_tag, employee_id, device_type, model_name, serial_number,
               assigned_date, warranty_expiry, os_version, mdm_compliant
        FROM hr_it.it_assets
        WHERE employee_id = %s
        ORDER BY assigned_date ASC
        """,
        (emp_id,),
    )
    return {"employee_id": emp_id, "count": len(rows), "assets": rows}


@mcp.tool
async def get_employee_tickets(employee_id: str) -> dict[str, Any]:
    """List recent HR and IT helpdesk tickets submitted for an employee."""
    emp_id = employee_id.strip().upper()
    logger.info("mcp_tool_call", tool="get_employee_tickets", employee_id=emp_id, trace_id=_MCP_TRACE_ID.get())
    rows = await _run_readonly_select(
        """
        SELECT ticket_id, employee_id, category, priority, subject, status,
               external_provider, external_item_id, created_at
        FROM hr_it.tickets
        WHERE employee_id = %s
        ORDER BY created_at DESC
        LIMIT 20
        """,
        (emp_id,),
    )
    return {"employee_id": emp_id, "count": len(rows), "tickets": rows}


@mcp.tool
async def list_department_directory(department: str) -> dict[str, Any]:
    """List employees in a department (non-sensitive organizational fields only)."""
    dept = department.strip()
    logger.info("mcp_tool_call", tool="list_department_directory", department=dept, trace_id=_MCP_TRACE_ID.get())
    rows = await _run_readonly_select(
        """
        SELECT employee_id, full_name, department, role_title, location, manager_id, employment_status
        FROM hr_it.employees
        WHERE lower(department) = lower(%s)
        ORDER BY employee_id ASC
        """,
        (dept,),
    )
    return {"department": dept, "count": len(rows), "employees": rows}


@mcp.tool
async def run_readonly_hr_query(sql: str) -> dict[str, Any]:
    """Execute a single read-only SQL query against the hr_it schema (capped at 50 rows).

    Security is enforced directly by PostgreSQL's READ ONLY transaction and least-privilege
    dessq_mcp_ro role (5s statement timeout, no write permissions, no access to other schemas).
    """
    logger.info("mcp_tool_call", tool="run_readonly_hr_query", sql_preview=sql[:140], trace_id=_MCP_TRACE_ID.get())
    stripped = sql.strip().rstrip(";")
    if ";" in stripped:
        return {"ok": False, "error": "MULTI_STATEMENT_REJECTED", "message": "Only a single SQL statement is permitted."}
    try:
        rows = await _run_readonly_select(stripped)
        return {"ok": True, "row_count": len(rows), "rows": rows}
    except psycopg.Error as exc:
        logger.warning("mcp_sql_rejected", sqlstate=exc.sqlstate, error=str(exc), trace_id=_MCP_TRACE_ID.get())
        return {"ok": False, "error": exc.sqlstate or "DB_ERROR", "message": str(exc).splitlines()[0]}


app = mcp.http_app(
    path="/mcp",
    stateless_http=True,
    middleware=[Middleware(TraceHeaderMiddleware)],
)
