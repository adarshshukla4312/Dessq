-- Dessq Database Schema, Indexes, and Least-Privilege Roles
-- Runs automatically on first PostgreSQL container initialization.

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Logical isolation across operational data, RAG index, and observability telemetry.
CREATE SCHEMA IF NOT EXISTS hr_it;
CREATE SCHEMA IF NOT EXISTS rag;
CREATE SCHEMA IF NOT EXISTS observability;

-- ── Operational Schema: hr_it ────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS hr_it.employees (
    employee_id        TEXT PRIMARY KEY,
    full_name          TEXT NOT NULL,
    department         TEXT NOT NULL,
    role_title         TEXT NOT NULL,
    location           TEXT NOT NULL,
    manager_id         TEXT REFERENCES hr_it.employees (employee_id),
    hire_date          DATE NOT NULL,
    work_email         TEXT NOT NULL UNIQUE,
    personal_email     TEXT NOT NULL,
    phone_number       TEXT NOT NULL,
    home_address       TEXT NOT NULL,
    gov_id_pan         TEXT NOT NULL,
    bank_account_last4 CHAR(4) NOT NULL,
    employment_status  TEXT NOT NULL DEFAULT 'ACTIVE'
                       CHECK (employment_status IN ('ACTIVE', 'ON_LEAVE', 'OFFBOARDING', 'INACTIVE')),
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_employees_department ON hr_it.employees (department);
CREATE INDEX IF NOT EXISTS idx_employees_manager ON hr_it.employees (manager_id);

CREATE TABLE IF NOT EXISTS hr_it.leave_balances (
    employee_id      TEXT NOT NULL REFERENCES hr_it.employees (employee_id) ON DELETE CASCADE,
    fiscal_year      INT  NOT NULL,
    annual_total     INT  NOT NULL CHECK (annual_total >= 0),
    annual_used      INT  NOT NULL CHECK (annual_used >= 0),
    sick_total       INT  NOT NULL CHECK (sick_total >= 0),
    sick_used        INT  NOT NULL CHECK (sick_used >= 0),
    casual_total     INT  NOT NULL CHECK (casual_total >= 0),
    casual_used      INT  NOT NULL CHECK (casual_used >= 0),
    comp_off_balance INT  NOT NULL DEFAULT 0 CHECK (comp_off_balance >= 0),
    annual_remaining INT  GENERATED ALWAYS AS (annual_total - annual_used) STORED,
    sick_remaining   INT  GENERATED ALWAYS AS (sick_total - sick_used) STORED,
    casual_remaining INT  GENERATED ALWAYS AS (casual_total - casual_used) STORED,
    total_remaining  INT  GENERATED ALWAYS AS (
        (annual_total - annual_used)
        + (sick_total - sick_used)
        + (casual_total - casual_used)
        + comp_off_balance
    ) STORED,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (employee_id, fiscal_year)
);

CREATE TABLE IF NOT EXISTS hr_it.it_assets (
    asset_tag       TEXT PRIMARY KEY,
    employee_id     TEXT NOT NULL REFERENCES hr_it.employees (employee_id) ON DELETE CASCADE,
    device_type     TEXT NOT NULL,
    model_name      TEXT NOT NULL,
    serial_number   TEXT NOT NULL UNIQUE,
    assigned_date   DATE NOT NULL,
    warranty_expiry DATE NOT NULL,
    os_version      TEXT NOT NULL,
    mdm_compliant   BOOLEAN NOT NULL DEFAULT true,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_it_assets_employee ON hr_it.it_assets (employee_id);

CREATE SEQUENCE IF NOT EXISTS hr_it.ticket_number_seq START 1005;

CREATE TABLE IF NOT EXISTS hr_it.tickets (
    ticket_id         TEXT PRIMARY KEY,
    employee_id       TEXT NOT NULL REFERENCES hr_it.employees (employee_id),
    category          TEXT NOT NULL CHECK (category IN ('HR', 'IT')),
    priority          TEXT NOT NULL CHECK (priority IN ('LOW', 'MEDIUM', 'HIGH', 'URGENT')),
    subject           TEXT NOT NULL,
    description       TEXT NOT NULL,
    status            TEXT NOT NULL DEFAULT 'OPEN'
                      CHECK (status IN ('OPEN', 'IN_PROGRESS', 'WAITING', 'RESOLVED', 'CLOSED')),
    external_provider TEXT NOT NULL DEFAULT 'local_postgres',
    external_item_id  TEXT,
    trace_id          UUID,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_tickets_employee ON hr_it.tickets (employee_id);
CREATE INDEX IF NOT EXISTS idx_tickets_created_at ON hr_it.tickets (created_at DESC);

-- ── Retrieval Schema: rag ────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS rag.policy_documents (
    doc_id         TEXT PRIMARY KEY,
    slug           TEXT NOT NULL UNIQUE,
    title          TEXT NOT NULL,
    category       TEXT NOT NULL CHECK (category IN ('HR', 'IT')),
    version        TEXT NOT NULL,
    effective_date DATE NOT NULL,
    owner          TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    ingested_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS rag.policy_chunks (
    chunk_id        TEXT PRIMARY KEY,
    doc_id          TEXT NOT NULL REFERENCES rag.policy_documents (doc_id) ON DELETE CASCADE,
    section_heading TEXT NOT NULL,
    section_code    TEXT NOT NULL,
    chunk_index     INT  NOT NULL,
    content         TEXT NOT NULL,
    token_count     INT  NOT NULL,
    embedding       vector(768) NOT NULL,
    search_tsv      tsvector GENERATED ALWAYS AS (
        to_tsvector('english', coalesce(section_heading, '') || ' ' || content)
    ) STORED,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_policy_chunks_embedding_hnsw
    ON rag.policy_chunks USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

CREATE INDEX IF NOT EXISTS idx_policy_chunks_search_tsv
    ON rag.policy_chunks USING gin (search_tsv);

CREATE INDEX IF NOT EXISTS idx_policy_chunks_doc_id
    ON rag.policy_chunks (doc_id);

-- ── Observability Schema: observability ──────────────────────────────────────

CREATE TABLE IF NOT EXISTS observability.traces (
    trace_id            UUID PRIMARY KEY,
    session_id          TEXT,
    channel             TEXT NOT NULL CHECK (channel IN ('text', 'voice', 'eval', 'system')),
    status              TEXT NOT NULL CHECK (status IN ('in_progress', 'ok', 'blocked', 'refused', 'error')),
    query_preview       TEXT,
    routed_model        TEXT,
    complexity_tier     TEXT,
    guardrail_verdict   TEXT,
    total_duration_ms   DOUBLE PRECISION,
    failed_component    TEXT,
    error_code          TEXT,
    error_message       TEXT,
    metadata            JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at        TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_traces_created_at ON observability.traces (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_traces_status ON observability.traces (status);
CREATE INDEX IF NOT EXISTS idx_traces_failed_component ON observability.traces (failed_component)
    WHERE failed_component IS NOT NULL;

CREATE TABLE IF NOT EXISTS observability.spans (
    span_id             UUID PRIMARY KEY,
    trace_id            UUID NOT NULL REFERENCES observability.traces (trace_id) ON DELETE CASCADE,
    parent_span_id      UUID,
    component           TEXT NOT NULL,
    operation           TEXT NOT NULL,
    status              TEXT NOT NULL CHECK (status IN ('ok', 'blocked', 'refused', 'error')),
    duration_ms         DOUBLE PRECISION NOT NULL,
    error_code          TEXT,
    root_cause          TEXT,
    upstream_status     INT,
    upstream_request_id TEXT,
    attributes          JSONB NOT NULL DEFAULT '{}'::jsonb,
    started_at          TIMESTAMPTZ NOT NULL,
    ended_at            TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_spans_trace_id ON observability.spans (trace_id, started_at);
CREATE INDEX IF NOT EXISTS idx_spans_component ON observability.spans (component);

CREATE TABLE IF NOT EXISTS observability.voice_recordings (
    recording_id        UUID PRIMARY KEY,
    trace_id            UUID REFERENCES observability.traces (trace_id) ON DELETE SET NULL,
    direction           TEXT NOT NULL CHECK (direction IN ('inbound', 'outbound')),
    file_path           TEXT NOT NULL,
    mime_type           TEXT NOT NULL,
    byte_size           INT  NOT NULL,
    sha256              TEXT NOT NULL,
    duration_seconds    DOUBLE PRECISION,
    provider            TEXT NOT NULL,
    model               TEXT NOT NULL,
    upstream_request_id TEXT,
    transcript          TEXT,
    confidence          DOUBLE PRECISION,
    word_timings        JSONB,
    guardrail_verdict   TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_voice_recordings_trace_id ON observability.voice_recordings (trace_id);
CREATE INDEX IF NOT EXISTS idx_voice_recordings_created_at ON observability.voice_recordings (created_at DESC);

-- ── Least-Privilege Role for MCP Postgres Server ─────────────────────────────
-- Enforced by the PostgreSQL engine itself: read-only transactions, 5s timeout,
-- and strict schema isolation to hr_it only (no access to rag or observability).

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'dessq_mcp_ro') THEN
        CREATE ROLE dessq_mcp_ro LOGIN PASSWORD 'dessq_mcp_ro_dev';
    END IF;
END
$$;

ALTER ROLE dessq_mcp_ro SET default_transaction_read_only = on;
ALTER ROLE dessq_mcp_ro SET statement_timeout = '5000ms';
ALTER ROLE dessq_mcp_ro SET search_path = hr_it;

REVOKE ALL ON SCHEMA public FROM dessq_mcp_ro;
REVOKE ALL ON SCHEMA rag FROM dessq_mcp_ro;
REVOKE ALL ON SCHEMA observability FROM dessq_mcp_ro;
REVOKE ALL ON ALL TABLES IN SCHEMA rag FROM dessq_mcp_ro;
REVOKE ALL ON ALL TABLES IN SCHEMA observability FROM dessq_mcp_ro;

GRANT USAGE ON SCHEMA hr_it TO dessq_mcp_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA hr_it TO dessq_mcp_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA hr_it GRANT SELECT ON TABLES TO dessq_mcp_ro;
