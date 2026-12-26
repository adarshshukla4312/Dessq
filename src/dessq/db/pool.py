"""Async psycopg3 connection pool with pgvector registration."""

from __future__ import annotations

from pgvector.psycopg import register_vector_async
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from dessq.errors import Component, DatabaseError
from dessq.observability.tracing import sql_trace_comment


async def _configure_vector_conn(conn: AsyncConnection) -> None:
    await register_vector_async(conn)


async def create_app_pool(dsn: str, *, min_size: int = 2, max_size: int = 10) -> AsyncConnectionPool:
    """Create and open an async pool with pgvector codecs registered."""
    pool = AsyncConnectionPool(
        conninfo=dsn,
        min_size=min_size,
        max_size=max_size,
        open=False,
        configure=_configure_vector_conn,
        kwargs={"autocommit": True},
    )
    try:
        await pool.open(wait=True, timeout=15.0)
        return pool
    except Exception as exc:
        raise DatabaseError(
            component=Component.DB_POSTGRES,
            error_code="DB_POOL_OPEN_FAILED",
            message=f"Failed to connect to PostgreSQL: {type(exc).__name__}",
            retryable=True,
            detail={"reason": str(exc)},
        ) from exc


async def execute_traced_query(
    pool: AsyncConnectionPool,
    query: str,
    params: tuple | list | None = None,
) -> list[dict]:
    """Execute a SELECT query tagged with the active trace SQL comment."""
    tagged_sql = sql_trace_comment() + query
    async with pool.connection() as conn:
        cur = await conn.execute(tagged_sql, params or ())
        rows = await cur.fetchall()
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, r, strict=True)) for r in rows]
