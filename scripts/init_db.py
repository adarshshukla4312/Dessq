"""Idempotent database initializer for managed PostgreSQL (e.g. Render Postgres).

Reuses the canonical SQL files under `db/init/`:
- `001_schema_and_roles.sql` (schemas, pgvector HNSW/GIN indexes, tables)
- `002_seed_hr_it.sql` (synthetic HR/IT seed data, ON CONFLICT DO NOTHING)

Unlike local Docker initdb, this script strips the hardcoded dev role password
from `001_schema_and_roles.sql` and provisions the read-only MCP role safely
using `MCP_DB_USER` / `MCP_DB_PASSWORD` (or the password parsed from
`MCP_DATABASE_URL`). Secrets and connection strings are never printed.

Usage:
    python scripts/init_db.py
    python scripts/init_db.py --skip-seed
    python scripts/init_db.py --skip-role
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

import psycopg
from psycopg import sql

ROOT_DIR = Path(__file__).resolve().parent.parent
INIT_DIR = ROOT_DIR / "db" / "init"
SCHEMA_FILE = INIT_DIR / "001_schema_and_roles.sql"
SEED_FILE = INIT_DIR / "002_seed_hr_it.sql"
ROLE_SECTION_MARKER = "-- ── Least-Privilege Role for MCP Postgres Server"


def _resolve_mcp_role_credentials() -> tuple[str, str | None]:
    user = os.getenv("MCP_DB_USER", "").strip()
    password = os.getenv("MCP_DB_PASSWORD", "").strip() or None
    mcp_url = os.getenv("MCP_DATABASE_URL", "").strip()

    if mcp_url and (not user or password is None):
        parsed = urlparse(mcp_url)
        if not user and parsed.username:
            user = unquote(parsed.username)
        if password is None and parsed.password:
            password = unquote(parsed.password)

    return user or "dessq_mcp_ro", password


def _load_schema_ddl_only() -> str:
    content = SCHEMA_FILE.read_text(encoding="utf-8")
    if ROLE_SECTION_MARKER not in content:
        raise RuntimeError(
            f"Expected marker {ROLE_SECTION_MARKER!r} not found in {SCHEMA_FILE}; "
            "refusing to run role block with hardcoded dev credentials."
        )
    return content.split(ROLE_SECTION_MARKER, maxsplit=1)[0].strip()


def _provision_readonly_role(conn: psycopg.Connection, role: str, password: str) -> None:
    role_ident = sql.Identifier(role)

    with conn.transaction():
        exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
        if exists:
            conn.execute(
                sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD {}").format(
                    role_ident, sql.Literal(password)
                )
            )
            role_action = "updated"
        else:
            conn.execute(
                sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                    role_ident, sql.Literal(password)
                )
            )
            role_action = "created"

        conn.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(role_ident))
        conn.execute(sql.SQL("ALTER ROLE {} SET statement_timeout = '5000ms'").format(role_ident))
        conn.execute(sql.SQL("ALTER ROLE {} SET search_path = hr_it").format(role_ident))

    # On managed Postgres 16 (including Render), the default database user may not
    # own the `public` schema, so treat revoking `public` as best-effort.
    try:
        with conn.transaction():
            conn.execute(sql.SQL("REVOKE ALL ON SCHEMA public FROM {}").format(role_ident))
    except psycopg.errors.InsufficientPrivilege:
        print(
            f"Note: skipped REVOKE ALL ON SCHEMA public from {role} "
            "(insufficient privilege on managed DB; PG16 restricts public CREATE by default)."
        )

    with conn.transaction():
        conn.execute(sql.SQL("REVOKE ALL ON SCHEMA rag FROM {}").format(role_ident))
        conn.execute(sql.SQL("REVOKE ALL ON SCHEMA observability FROM {}").format(role_ident))
        conn.execute(sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA rag FROM {}").format(role_ident))
        conn.execute(
            sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA observability FROM {}").format(role_ident)
        )
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA hr_it TO {}").format(role_ident))
        conn.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA hr_it TO {}").format(role_ident))
        conn.execute(
            sql.SQL("ALTER DEFAULT PRIVILEGES IN SCHEMA hr_it GRANT SELECT ON TABLES TO {}").format(
                role_ident
            )
        )

    print(f"MCP read-only role '{role}' {role_action} with hr_it SELECT-only privileges.")


def _print_counts(conn: psycopg.Connection) -> None:
    tables = ("employees", "leave_balances", "it_assets", "tickets")
    counts = []
    for table in tables:
        row = conn.execute(
            sql.SQL("SELECT count(*) FROM {}.{}").format(
                sql.Identifier("hr_it"), sql.Identifier(table)
            )
        ).fetchone()
        counts.append(f"hr_it.{table}={row[0] if row else 0}")
    print("Table counts: " + ", ".join(counts))


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialize Dessq PostgreSQL schema, role, and seed data.")
    parser.add_argument("--skip-seed", action="store_true", help="Skip 002_seed_hr_it.sql.")
    parser.add_argument(
        "--skip-role",
        action="store_true",
        help="Skip creating/updating the read-only MCP role.",
    )
    args = parser.parse_args()

    database_url = os.getenv("DATABASE_URL", "").strip()
    if not database_url:
        print("Error: DATABASE_URL environment variable is required.", file=sys.stderr)
        return 1

    schema_sql = _load_schema_ddl_only()
    seed_sql = SEED_FILE.read_text(encoding="utf-8") if not args.skip_seed else ""
    mcp_role, mcp_password = _resolve_mcp_role_credentials()

    with psycopg.connect(database_url, autocommit=True) as conn:
        with conn.transaction():
            conn.execute(schema_sql)
        print(f"Applied schema DDL from {SCHEMA_FILE.name} (pgvector + hr_it/rag/observability).")

        if not args.skip_seed:
            with conn.transaction():
                conn.execute(seed_sql)
            print(f"Applied idempotent seed data from {SEED_FILE.name}.")

        if args.skip_role:
            print("Skipped MCP read-only role provisioning (--skip-role).")
        elif mcp_password is None:
            print(
                f"Skipped MCP read-only role '{mcp_role}': set MCP_DB_PASSWORD "
                "(or MCP_DATABASE_URL with a password) to create/update it.",
                file=sys.stderr,
            )
        else:
            try:
                _provision_readonly_role(conn, mcp_role, mcp_password)
            except psycopg.errors.InsufficientPrivilege as exc:
                print(
                    f"Error: insufficient privilege to manage role '{mcp_role}': {exc}\n"
                    "Create the read-only role from your managed DB dashboard/admin user, "
                    "grant USAGE and SELECT on schema hr_it, revoke rag/observability, "
                    "then re-run with --skip-role.",
                    file=sys.stderr,
                )
                return 2

        _print_counts(conn)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
