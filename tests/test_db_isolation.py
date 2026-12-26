"""Tests verifying database-engine-level read-only isolation for the MCP role."""

from __future__ import annotations

import psycopg
import pytest

from dessq.config import get_settings


@pytest.mark.asyncio
async def test_mcp_role_reads_hr_it_and_cannot_mutate_or_read_other_schemas() -> None:
    settings = get_settings()
    async with await psycopg.AsyncConnection.connect(
        settings.mcp_database_url, autocommit=True
    ) as conn:
        cur = await conn.execute(
            "SELECT employee_id, annual_remaining, sick_remaining, casual_remaining, comp_off_balance, total_remaining "
            "FROM hr_it.leave_balances WHERE employee_id = %s",
            ("E102",),
        )
        row = await cur.fetchone()
        assert row == ("E102", 12, 8, 3, 1, 24)

        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            await conn.execute("DELETE FROM hr_it.employees WHERE employee_id = 'E102'")

        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            await conn.execute(
                "INSERT INTO hr_it.tickets (ticket_id, employee_id, category, priority, subject, description) "
                "VALUES ('DSQ-BAD', 'E102', 'IT', 'LOW', 'x', 'y')"
            )

        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            await conn.execute("SELECT * FROM observability.traces LIMIT 1")

        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            await conn.execute("SELECT * FROM rag.policy_chunks LIMIT 1")
