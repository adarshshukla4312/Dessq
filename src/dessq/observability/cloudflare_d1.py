"""Unified Cloudflare D1 telemetry mirror with secret scrubbing and R2 spillover safety valve.

PostgreSQL stays the fast local primary store for the Trace sidebar. When Cloudflare
D1 credentials are configured, every completed trace, span batch, and voice recording
record is scrubbed and mirrored asynchronously from a background daemon thread (zero
hot-path latency). If D1 approaches its 500 MB free-tier cap while no archiver PC is
online, the writer thread spills the oldest batch to R2 (`archives/d1_spillover/`)
and deletes those rows from D1 only after R2 confirms HTTP 200.
"""

from __future__ import annotations

import json
import queue
import threading
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx

from dessq.config import Settings
from dessq.observability.logging import _scrub_value, get_logger
from dessq.voice.r2_store import CloudflareR2Client

logger = get_logger("dessq.observability.d1")

# Cloudflare D1 enforces a hard cap of 100 bound parameters per SQL statement.
# Each spans row has 14 columns -> 7 * 14 = 98 <= 100.
SPAN_CHUNK_SIZE = 7
ID_CHUNK_SIZE = 50
PRUNE_CHECK_EVERY_WRITES = 25
SIZE_CHECK_EVERY_WRITES = 100
SPILLOVER_PREFIX = "archives/d1_spillover"

_SENSITIVE_HR_KEYS = frozenset(
    {
        "work_email",
        "personal_email",
        "email",
        "phone_number",
        "phone",
        "home_address",
        "address",
        "gov_id_pan",
        "pan",
        "bank_account_last4",
        "date_of_birth",
        "dob",
    }
)

TRACES_DDL = """
CREATE TABLE IF NOT EXISTS traces (
    trace_id TEXT PRIMARY KEY,
    app_env TEXT,
    session_id TEXT,
    channel TEXT,
    status TEXT,
    query_preview TEXT,
    routed_model TEXT,
    complexity_tier TEXT,
    guardrail_verdict TEXT,
    total_duration_ms REAL,
    failed_component TEXT,
    error_code TEXT,
    error_message TEXT,
    metadata TEXT,
    created_at TEXT,
    completed_at TEXT
)
"""

SPANS_DDL = """
CREATE TABLE IF NOT EXISTS spans (
    span_id TEXT PRIMARY KEY,
    trace_id TEXT NOT NULL,
    parent_span_id TEXT,
    component TEXT,
    operation TEXT,
    status TEXT,
    duration_ms REAL,
    error_code TEXT,
    root_cause TEXT,
    upstream_status INTEGER,
    upstream_request_id TEXT,
    attributes TEXT,
    started_at TEXT,
    ended_at TEXT
)
"""

VOICE_RECORDINGS_DDL = """
CREATE TABLE IF NOT EXISTS voice_recordings (
    recording_id TEXT PRIMARY KEY,
    trace_id TEXT,
    direction TEXT,
    file_path TEXT,
    r2_key TEXT,
    mime_type TEXT,
    byte_size INTEGER,
    sha256 TEXT,
    duration_seconds REAL,
    provider TEXT,
    model TEXT,
    upstream_request_id TEXT,
    transcript TEXT,
    confidence REAL,
    word_timings TEXT,
    guardrail_verdict TEXT,
    created_at TEXT
)
"""

INDEX_DDLS = (
    "CREATE INDEX IF NOT EXISTS idx_traces_created_at ON traces (created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_traces_status ON traces (status)",
    "CREATE INDEX IF NOT EXISTS idx_spans_trace_id ON spans (trace_id)",
    "CREATE INDEX IF NOT EXISTS idx_voice_trace_id ON voice_recordings (trace_id)",
    "CREATE INDEX IF NOT EXISTS idx_voice_created_at ON voice_recordings (created_at DESC)",
)

TRACE_COLUMNS = (
    "trace_id",
    "app_env",
    "session_id",
    "channel",
    "status",
    "query_preview",
    "routed_model",
    "complexity_tier",
    "guardrail_verdict",
    "total_duration_ms",
    "failed_component",
    "error_code",
    "error_message",
    "metadata",
    "created_at",
    "completed_at",
)

SPAN_COLUMNS = (
    "span_id",
    "trace_id",
    "parent_span_id",
    "component",
    "operation",
    "status",
    "duration_ms",
    "error_code",
    "root_cause",
    "upstream_status",
    "upstream_request_id",
    "attributes",
    "started_at",
    "ended_at",
)

VOICE_COLUMNS = (
    "recording_id",
    "trace_id",
    "direction",
    "file_path",
    "r2_key",
    "mime_type",
    "byte_size",
    "sha256",
    "duration_seconds",
    "provider",
    "model",
    "upstream_request_id",
    "transcript",
    "confidence",
    "word_timings",
    "guardrail_verdict",
    "created_at",
)


def _normalize_param(value: Any) -> str | int | float | None:
    if value is None or isinstance(value, (str, int, float)):
        return value
    if isinstance(value, bool):
        return int(value)
    return str(value)


def sanitize_for_d1(value: Any) -> Any:
    """Scrub secrets and mask sensitive HR fields before telemetry leaves the VM."""
    scrubbed = _scrub_value(value)
    if isinstance(scrubbed, dict):
        out: dict[Any, Any] = {}
        for k, v in scrubbed.items():
            if str(k).lower() in _SENSITIVE_HR_KEYS:
                out[k] = "[REDACTED_PII_FIELD]"
            else:
                out[k] = sanitize_for_d1(v)
        return out
    if isinstance(scrubbed, list):
        return [sanitize_for_d1(item) for item in scrubbed]
    if isinstance(scrubbed, tuple):
        return [sanitize_for_d1(item) for item in scrubbed]
    return scrubbed


def _format_cf_errors(body: dict[str, Any]) -> str:
    errs = body.get("errors") or []
    parts: list[str] = []
    for err in errs[:3]:
        if isinstance(err, dict):
            code = err.get("code", "")
            msg = str(err.get("message", ""))[:160]
            parts.append(f"{code}: {msg}" if code else msg)
        else:
            parts.append(str(err)[:160])
    return "; ".join(parts) or "unknown Cloudflare D1 error"


class CloudflareD1Client:
    """Thread-safe REST client for Cloudflare D1 with strict <=100 param enforcement."""

    def __init__(
        self,
        *,
        account_id: str,
        api_token: str,
        database_id: str = "",
        timeout_s: float = 8.0,
    ) -> None:
        self._account_id = account_id.strip()
        self._api_token = api_token.strip()
        self._database_id = database_id.strip()
        self._timeout_s = float(timeout_s)
        self._tls = threading.local()

    @property
    def database_id(self) -> str:
        return self._database_id

    def _client(self) -> httpx.Client:
        cli = getattr(self._tls, "client", None)
        if cli is None:
            cli = httpx.Client(timeout=self._timeout_s)
            self._tls.client = cli
        return cli

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_token}",
            "Content-Type": "application/json",
        }

    def query(self, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
        if not self._database_id:
            raise RuntimeError("CLOUDFLARE_D1_DATABASE_ID is not configured")
        safe_params = [_normalize_param(p) for p in (params or [])]
        if len(safe_params) > 100:
            raise ValueError(f"D1 query exceeds 100 bound parameter limit ({len(safe_params)})")

        url = (
            f"https://api.cloudflare.com/client/v4/accounts/{self._account_id}"
            f"/d1/database/{self._database_id}/query"
        )
        payload = {"sql": sql, "params": safe_params}

        last_err = ""
        for attempt in range(2):
            try:
                resp = self._client().post(url, headers=self._headers(), json=payload)
            except httpx.HTTPError as exc:
                last_err = f"{type(exc).__name__}: {str(exc)[:140]}"
                if attempt == 0:
                    time.sleep(0.3)
                    continue
                raise RuntimeError(f"D1 request failed: {last_err}") from exc

            if resp.status_code in (429, 502, 503, 504) and attempt == 0:
                time.sleep(0.3)
                continue
            if resp.status_code != 200:
                try:
                    detail = _format_cf_errors(resp.json())
                except Exception:  # noqa: BLE001
                    detail = resp.text[:160]
                raise RuntimeError(f"D1 HTTP {resp.status_code}: {detail}")

            body = resp.json()
            if not body.get("success", False):
                raise RuntimeError(f"D1 API error: {_format_cf_errors(body)}")
            results = body.get("result") or []
            if not results:
                return []
            first = results[0]
            if isinstance(first, dict) and not first.get("success", True):
                raise RuntimeError(f"D1 statement failed: {first.get('error', 'unknown')}")
            rows = first.get("results") if isinstance(first, dict) else []
            return list(rows) if isinstance(rows, list) else []

        raise RuntimeError(last_err or "D1 query failed")

    def get_database_info(self) -> dict[str, Any]:
        if not self._database_id:
            raise RuntimeError("CLOUDFLARE_D1_DATABASE_ID is not configured")
        url = (
            f"https://api.cloudflare.com/client/v4/accounts/{self._account_id}"
            f"/d1/database/{self._database_id}"
        )
        resp = self._client().get(url, headers=self._headers())
        if resp.status_code != 200:
            raise RuntimeError(f"D1 info HTTP {resp.status_code}")
        body = resp.json()
        return dict(body.get("result") or {})

    def list_databases(self) -> list[dict[str, Any]]:
        url = f"https://api.cloudflare.com/client/v4/accounts/{self._account_id}/d1/database"
        resp = self._client().get(url, headers=self._headers())
        if resp.status_code != 200:
            raise RuntimeError(f"D1 list HTTP {resp.status_code}")
        return list(resp.json().get("result") or [])

    def create_database(self, name: str) -> dict[str, Any]:
        url = f"https://api.cloudflare.com/client/v4/accounts/{self._account_id}/d1/database"
        resp = self._client().post(url, headers=self._headers(), json={"name": name})
        if resp.status_code not in (200, 201):
            try:
                detail = _format_cf_errors(resp.json())
            except Exception:  # noqa: BLE001
                detail = resp.text[:160]
            raise RuntimeError(f"D1 create HTTP {resp.status_code}: {detail}")
        return dict(resp.json().get("result") or {})


def ensure_d1_schema(client: CloudflareD1Client) -> None:
    """Create Dessq telemetry tables and indexes idempotently in Cloudflare D1."""
    client.query(TRACES_DDL)
    client.query(SPANS_DDL)
    client.query(VOICE_RECORDINGS_DDL)
    for idx in INDEX_DDLS:
        client.query(idx)


def write_trace_to_d1(
    client: CloudflareD1Client,
    trace_row: dict[str, Any],
    span_rows: list[dict[str, Any]],
) -> None:
    """Insert or replace one trace and chunk-insert its spans respecting D1's 100-param cap."""
    placeholders = ", ".join("?" for _ in TRACE_COLUMNS)
    col_sql = ", ".join(TRACE_COLUMNS)
    client.query(
        f"INSERT OR REPLACE INTO traces ({col_sql}) VALUES ({placeholders})",
        [trace_row.get(c) for c in TRACE_COLUMNS],
    )

    if not span_rows:
        return
    span_col_sql = ", ".join(SPAN_COLUMNS)
    row_ph = "(" + ", ".join("?" for _ in SPAN_COLUMNS) + ")"
    for i in range(0, len(span_rows), SPAN_CHUNK_SIZE):
        chunk = span_rows[i : i + SPAN_CHUNK_SIZE]
        values_sql = ", ".join(row_ph for _ in chunk)
        params: list[Any] = []
        for s in chunk:
            params.extend(s.get(c) for c in SPAN_COLUMNS)
        client.query(
            f"INSERT OR REPLACE INTO spans ({span_col_sql}) VALUES {values_sql}",
            params,
        )


def write_voice_recording_to_d1(client: CloudflareD1Client, row: dict[str, Any]) -> None:
    placeholders = ", ".join("?" for _ in VOICE_COLUMNS)
    col_sql = ", ".join(VOICE_COLUMNS)
    client.query(
        f"INSERT OR REPLACE INTO voice_recordings ({col_sql}) VALUES ({placeholders})",
        [row.get(c) for c in VOICE_COLUMNS],
    )


def delete_traces_by_ids(client: CloudflareD1Client, trace_ids: list[str]) -> dict[str, int]:
    """Chunk-delete traces and cascading spans/voice_recordings from D1."""
    if not trace_ids:
        return {"traces": 0, "spans": 0, "voice_recordings": 0}
    for i in range(0, len(trace_ids), ID_CHUNK_SIZE):
        chunk = trace_ids[i : i + ID_CHUNK_SIZE]
        ph = ", ".join("?" for _ in chunk)
        client.query(f"DELETE FROM spans WHERE trace_id IN ({ph})", chunk)
        client.query(f"DELETE FROM voice_recordings WHERE trace_id IN ({ph})", chunk)
        client.query(f"DELETE FROM traces WHERE trace_id IN ({ph})", chunk)
    return {"traces": len(trace_ids)}


def spill_oldest_batch_to_r2(
    d1: CloudflareD1Client,
    r2: CloudflareR2Client,
    *,
    batch_size: int = 200,
) -> dict[str, Any]:
    """Copy oldest D1 traces/spans/voice rows to R2 NDJSON, then delete only after HTTP 200."""
    oldest = d1.query(
        f"SELECT {', '.join(TRACE_COLUMNS)} FROM traces ORDER BY created_at ASC LIMIT ?",
        [int(batch_size)],
    )
    if not oldest:
        return {"spilled_traces": 0, "r2_key": None}

    trace_ids = [str(r["trace_id"]) for r in oldest if r.get("trace_id")]
    spans: list[dict[str, Any]] = []
    voice_rows: list[dict[str, Any]] = []
    for i in range(0, len(trace_ids), ID_CHUNK_SIZE):
        chunk = trace_ids[i : i + ID_CHUNK_SIZE]
        ph = ", ".join("?" for _ in chunk)
        spans.extend(d1.query(f"SELECT {', '.join(SPAN_COLUMNS)} FROM spans WHERE trace_id IN ({ph})", chunk))
        voice_rows.extend(
            d1.query(
                f"SELECT {', '.join(VOICE_COLUMNS)} FROM voice_recordings WHERE trace_id IN ({ph})",
                chunk,
            )
        )

    ts = datetime.now(UTC).strftime("%Y-%m-%dT%H-%M-%SZ")
    r2_key = f"{SPILLOVER_PREFIX}/{ts}_{uuid.uuid4().hex[:8]}.jsonl"
    lines: list[str] = []
    for t in oldest:
        lines.append(json.dumps({"table": "traces", "row": t}, ensure_ascii=False, default=str))
    for s in spans:
        lines.append(json.dumps({"table": "spans", "row": s}, ensure_ascii=False, default=str))
    for v in voice_rows:
        lines.append(
            json.dumps({"table": "voice_recordings", "row": v}, ensure_ascii=False, default=str)
        )
    payload = ("\n".join(lines) + "\n").encode("utf-8")

    # Safety rule: upload to R2 FIRST; only delete from D1 if R2 succeeds without raising.
    r2.put_bytes(
        r2_key,
        payload,
        content_type="application/x-ndjson",
        cache_control="private, max-age=31536000, immutable",
        if_none_match_star=True,
    )
    delete_traces_by_ids(d1, trace_ids)
    logger.warning(
        "cloudflare_d1_spillover_completed",
        r2_key=r2_key,
        traces=len(trace_ids),
        spans=len(spans),
        voice_recordings=len(voice_rows),
    )
    return {
        "spilled_traces": len(trace_ids),
        "spilled_spans": len(spans),
        "spilled_voice": len(voice_rows),
        "r2_key": r2_key,
    }


class CloudflareD1Mirror:
    """Non-blocking background mirror writing Dessq telemetry into Cloudflare D1."""

    def __init__(
        self,
        client: CloudflareD1Client | None,
        *,
        r2_client: CloudflareR2Client | None = None,
        app_env: str = "production",
        max_traces: int = 10000,
        spillover_mb: float = 400.0,
        scrub_pii: bool = True,
        max_queue_size: int = 512,
    ) -> None:
        self._client = client
        self._r2_client = r2_client
        self._app_env = app_env
        self._max_traces = max_traces
        self._spillover_bytes = int(spillover_mb * 1024 * 1024)
        self._scrub_pii = scrub_pii
        self._schema_ready = False
        self._queue: queue.Queue[tuple[str, Any] | None] = queue.Queue(maxsize=max_queue_size)
        self._stop = threading.Event()
        self._writes = 0
        self._dropped = 0
        self._errors = 0
        self._spills = 0
        self._last_error: str | None = None
        self._worker: threading.Thread | None = None
        if self._client is not None:
            self._worker = threading.Thread(
                target=self._run, name="dessq-d1-writer", daemon=True
            )
            self._worker.start()

    @classmethod
    def from_settings(
        cls, settings: Settings, *, r2_client: CloudflareR2Client | None = None
    ) -> CloudflareD1Mirror:
        if not settings.cf_d1_enabled:
            return cls(None, app_env=settings.app_env)
        client = CloudflareD1Client(
            account_id=settings.cloudflare_account_id,
            api_token=settings.resolved_d1_api_token,
            database_id=settings.cloudflare_d1_database_id,
            timeout_s=settings.cf_d1_timeout_s,
        )
        logger.info(
            "cloudflare_d1_mirror_enabled",
            database_id=settings.cloudflare_d1_database_id,
            spillover_enabled=r2_client is not None,
        )
        return cls(
            client,
            r2_client=r2_client,
            app_env=settings.app_env,
            max_traces=settings.cf_d1_max_traces,
            spillover_mb=settings.cf_d1_spillover_mb,
            scrub_pii=settings.cf_scrub_pii,
        )

    @property
    def enabled(self) -> bool:
        return self._client is not None

    @property
    def client(self) -> CloudflareD1Client | None:
        return self._client

    def _clean(self, value: Any) -> Any:
        return sanitize_for_d1(value) if self._scrub_pii else value

    def enqueue_trace(self, ctx: Any) -> None:
        """Convert a TraceContext into scrubbed D1 rows and enqueue asynchronously."""
        if not self.enabled:
            return
        completed_at = ctx.completed_at or datetime.now(UTC)
        trace_row = {
            "trace_id": ctx.trace_id,
            "app_env": self._app_env,
            "session_id": ctx.session_id,
            "channel": ctx.channel,
            "status": ctx.status,
            "query_preview": self._clean(ctx.query_preview),
            "routed_model": ctx.routed_model,
            "complexity_tier": ctx.complexity_tier,
            "guardrail_verdict": ctx.guardrail_verdict,
            "total_duration_ms": round(ctx.total_duration_ms, 2),
            "failed_component": ctx.failed_component,
            "error_code": ctx.error_code,
            "error_message": self._clean(ctx.error_message),
            "metadata": json.dumps(self._clean(ctx.metadata), ensure_ascii=False, default=str),
            "created_at": ctx.started_at.isoformat(),
            "completed_at": completed_at.isoformat(),
        }
        span_rows = [
            {
                "span_id": sp.span_id,
                "trace_id": sp.trace_id,
                "parent_span_id": sp.parent_span_id,
                "component": sp.component,
                "operation": sp.operation,
                "status": sp.status,
                "duration_ms": round(sp.duration_ms, 2),
                "error_code": sp.error_code,
                "root_cause": self._clean(sp.root_cause),
                "upstream_status": sp.upstream_status,
                "upstream_request_id": sp.upstream_request_id,
                "attributes": json.dumps(self._clean(sp.attributes), ensure_ascii=False, default=str),
                "started_at": sp.started_at.isoformat(),
                "ended_at": sp.ended_at.isoformat(),
            }
            for sp in ctx.spans
        ]
        try:
            self._queue.put_nowait(("trace", (trace_row, span_rows)))
        except queue.Full:
            self._dropped += 1
            logger.warning("cloudflare_d1_queue_full_dropped", trace_id=ctx.trace_id)

    def enqueue_voice_recording(self, row: dict[str, Any]) -> None:
        if not self.enabled:
            return
        cleaned = {
            **row,
            "transcript": self._clean(row.get("transcript")),
            "word_timings": (
                json.dumps(self._clean(row["word_timings"]), ensure_ascii=False, default=str)
                if isinstance(row.get("word_timings"), (list, dict))
                else row.get("word_timings")
            ),
        }
        try:
            self._queue.put_nowait(("voice", cleaned))
        except queue.Full:
            self._dropped += 1

    def _maybe_safety_spill(self) -> None:
        if self._client is None or self._r2_client is None:
            return
        if self._writes == 0:
            return
        need_spill = False
        if self._writes % PRUNE_CHECK_EVERY_WRITES == 0:
            cnt_rows = self._client.query("SELECT COUNT(*) AS cnt FROM traces")
            if cnt_rows and int(cnt_rows[0].get("cnt", 0)) > self._max_traces:
                need_spill = True
        if not need_spill and self._writes % SIZE_CHECK_EVERY_WRITES == 0:
            info = self._client.get_database_info()
            if int(info.get("file_size", 0)) >= self._spillover_bytes:
                need_spill = True
        if need_spill:
            res = spill_oldest_batch_to_r2(self._client, self._r2_client, batch_size=200)
            if res["spilled_traces"] > 0:
                self._spills += 1

    def _run(self) -> None:
        assert self._client is not None
        while not self._stop.is_set():
            try:
                item = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if item is None:
                self._queue.task_done()
                break
            kind, payload = item
            try:
                if not self._schema_ready:
                    ensure_d1_schema(self._client)
                    self._schema_ready = True
                if kind == "trace":
                    trace_row, span_rows = payload
                    write_trace_to_d1(self._client, trace_row, span_rows)
                elif kind == "voice":
                    write_voice_recording_to_d1(self._client, payload)
                self._writes += 1
                self._maybe_safety_spill()
            except Exception as exc:  # noqa: BLE001
                self._errors += 1
                self._last_error = f"{type(exc).__name__}: {str(exc)[:140]}"
                logger.warning("cloudflare_d1_write_failed", kind=kind, error=self._last_error)
            finally:
                self._queue.task_done()

    def flush(self, timeout_s: float = 5.0) -> None:
        if not self.enabled:
            return
        deadline = time.monotonic() + timeout_s
        while self._queue.unfinished_tasks > 0 and time.monotonic() < deadline:
            time.sleep(0.05)

    def close(self, timeout_s: float = 3.0) -> None:
        if not self.enabled or self._worker is None:
            return
        self.flush(timeout_s=timeout_s)
        self._stop.set()
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        self._worker.join(timeout=timeout_s)

    def health(self) -> dict[str, Any]:
        if not self.enabled or self._client is None:
            return {"status": "disabled"}
        return {
            "status": "ok" if self._errors == 0 else "degraded",
            "database_id": self._client.database_id,
            "writes": self._writes,
            "dropped": self._dropped,
            "spills": self._spills,
            "errors": self._errors,
            "last_error": self._last_error,
        }
