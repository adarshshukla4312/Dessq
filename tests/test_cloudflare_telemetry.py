"""Offline unit tests for Cloudflare D1 mirror, R2 SigV4 client, spillover, and archiver."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from dessq.observability.cloudflare_d1 import (
    SPAN_CHUNK_SIZE,
    sanitize_for_d1,
    spill_oldest_batch_to_r2,
    write_trace_to_d1,
)
from dessq.voice.r2_store import build_voice_r2_key, sign_s3_v4_headers
from scripts.archive_cloudflare import (
    assert_within_repo_root,
    run_archive,
    verify_staged_archive,
)


class _FakeD1:
    def __init__(self) -> None:
        self.queries: list[tuple[str, list[Any]]] = []
        self.traces: list[dict[str, Any]] = []
        self.spans: list[dict[str, Any]] = []
        self.voice: list[dict[str, Any]] = []

    def query(self, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
        safe = list(params or [])
        assert len(safe) <= 100, f"Exceeded D1 100-param limit: {len(safe)}"
        self.queries.append((sql, safe))
        low = sql.strip().lower()
        if low.startswith("select") and "from traces" in low:
            return list(self.traces)
        if low.startswith("select") and "from spans" in low:
            return list(self.spans)
        if low.startswith("select") and "from voice_recordings" in low:
            return list(self.voice)
        if low.startswith("delete from traces"):
            self.traces = [t for t in self.traces if t["trace_id"] not in set(safe)]
        elif low.startswith("delete from spans"):
            self.spans = [s for s in self.spans if s["trace_id"] not in set(safe)]
        elif low.startswith("delete from voice_recordings"):
            self.voice = [v for v in self.voice if v["trace_id"] not in set(safe)]
        return []

    def get_database_info(self) -> dict[str, Any]:
        return {"file_size": 1024}


class _FakeR2:
    def __init__(self, *, fail_put: bool = False) -> None:
        self.objects: dict[str, bytes] = {}
        self.deleted: list[str] = []
        self.fail_put = fail_put

    def put_bytes(self, key: str, data: bytes, **_kwargs: Any) -> bool:
        if self.fail_put:
            raise RuntimeError("simulated R2 outage")
        if key in self.objects:
            return False
        self.objects[key] = data
        return True

    def get_bytes(self, key: str) -> bytes:
        return self.objects[key]

    def list_objects(self, *, prefix: str = "") -> list[dict[str, Any]]:
        return [
            {"key": k, "size": len(v), "etag": "etag", "last_modified": "2026-12-26T00:00:00Z"}
            for k, v in self.objects.items()
            if not prefix or k.startswith(prefix)
        ]

    def delete_object(self, key: str) -> None:
        self.deleted.append(key)
        self.objects.pop(key, None)


def test_sanitize_for_d1_masks_secrets_and_hr_pii() -> None:
    raw = {
        "api_key": "secret-12345",
        "work_email": "priya@dessq.internal",
        "gov_id_pan": "ABCDE1234F",
        "nested": {"phone_number": "+91-98450-11202", "employee_id": "E102"},
    }
    cleaned = sanitize_for_d1(raw)
    rendered = json.dumps(cleaned)
    assert "secret-12345" not in rendered
    assert "priya@dessq.internal" not in rendered
    assert "ABCDE1234F" not in rendered
    assert "+91-98450-11202" not in rendered
    assert cleaned["nested"]["employee_id"] == "E102"


def test_write_trace_chunks_spans_under_d1_param_limit() -> None:
    d1 = _FakeD1()
    trace = {"trace_id": "tr-1", "app_env": "test", "created_at": "2026-12-26T00:00:00+00:00"}
    spans = [{"span_id": f"sp-{i}", "trace_id": "tr-1"} for i in range(SPAN_CHUNK_SIZE * 2 + 3)]
    write_trace_to_d1(d1, trace, spans)  # type: ignore[arg-type]
    assert len(d1.queries) == 1 + 3


def test_sigv4_signing_is_deterministic_and_content_addressed_key() -> None:
    fixed = datetime(2026, 12, 26, 12, 0, 0, tzinfo=UTC)
    h1 = sign_s3_v4_headers(
        method="PUT",
        endpoint_url="https://acct.r2.cloudflarestorage.com",
        path="/dessq-voice/voice/ab/abc.mp3",
        payload=b"hello",
        access_key_id="AKTEST",
        secret_access_key="SKTEST",
        now=fixed,
    )
    h2 = sign_s3_v4_headers(
        method="PUT",
        endpoint_url="https://acct.r2.cloudflarestorage.com",
        path="/dessq-voice/voice/ab/abc.mp3",
        payload=b"hello",
        access_key_id="AKTEST",
        secret_access_key="SKTEST",
        now=fixed,
    )
    assert h1 == h2
    assert h1["Authorization"].startswith("AWS4-HMAC-SHA256 Credential=AKTEST/20261226/auto/s3/aws4_request")
    assert build_voice_r2_key("ABCDEF1234", "audio/mpeg", prefix="voice") == "voice/ab/abcdef1234.mp3"


def test_spillover_keeps_d1_rows_if_r2_upload_fails() -> None:
    d1 = _FakeD1()
    d1.traces = [{"trace_id": "t1", "created_at": "2026-12-26T00:00:00+00:00"}]
    d1.spans = [{"span_id": "s1", "trace_id": "t1"}]
    bad_r2 = _FakeR2(fail_put=True)
    with pytest.raises(RuntimeError, match="simulated R2 outage"):
        spill_oldest_batch_to_r2(d1, bad_r2)  # type: ignore[arg-type]
    assert len(d1.traces) == 1
    assert len(d1.spans) == 1

    good_r2 = _FakeR2()
    res = spill_oldest_batch_to_r2(d1, good_r2)  # type: ignore[arg-type]
    assert res["spilled_traces"] == 1
    assert len(d1.traces) == 0
    assert len(good_r2.objects) == 1


def test_archiver_verify_before_prune_and_root_guard(tmp_path: Path) -> None:
    repo_root = tmp_path / "repo"
    repo_root.mkdir()
    with pytest.raises(ValueError, match="must stay inside"):
        assert_within_repo_root(tmp_path / "outside", repo_root=repo_root)

    d1 = _FakeD1()
    d1.traces = [{"trace_id": "t1", "app_env": "production", "created_at": "2026-12-26T00:00:00+00:00"}]
    d1.spans = [{"span_id": "s1", "trace_id": "t1", "component": "api.gateway"}]
    d1.voice = [{"recording_id": "v1", "trace_id": "t1", "direction": "outbound"}]
    r2 = _FakeR2()
    r2.objects["voice/ab/abc.mp3"] = b"mp3-bytes"

    out_dir = repo_root / "archives"
    manifest = run_archive(d1=d1, r2=r2, out_root=out_dir, prune=True, repo_root=repo_root)  # type: ignore[arg-type]
    assert manifest["verified"] is True
    assert manifest["prune"]["executed"] is True
    assert len(d1.traces) == 0
    assert r2.deleted == ["voice/ab/abc.mp3"]

    snap_dir = out_dir / manifest["run_id"]
    with sqlite3.connect(snap_dir / "d1" / "archive.sqlite") as conn:
        assert conn.execute("SELECT COUNT(*) FROM traces").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM spans").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM voice_recordings").fetchone()[0] == 1

    # Tampered file must fail verification gate
    (snap_dir / "d1" / "traces.jsonl").write_text('{"corrupt": true}\n', encoding="utf-8")
    with pytest.raises(RuntimeError, match="checksum mismatch"):
        verify_staged_archive(
            snap_dir,
            expected_counts=manifest["counts"],
            jsonl_digests=manifest["jsonl_sha256"],
            r2_files=manifest["r2"]["files"],
        )
