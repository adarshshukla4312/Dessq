"""Agent-readable Cloudflare D1 + R2 archiver with verify-before-prune safety.

Mirrors the Kiaro pattern:
1. Freezes `cutoff_utc` so new traffic arriving during download is untouched.
2. Stages uncompressed JSONL tables (`d1/traces.jsonl`, `d1/spans.jsonl`,
   `d1/voice_recordings.jsonl`), a portable SQLite database (`d1/archive.sqlite`),
   all R2 voice audio (`r2/voice/`), and any R2 emergency spillover batches
   (`r2/spillover/`, merged seamlessly into `d1/`).
3. Verifies SHA-256 digests, JSONL line counts, SQLite row counts, and R2 byte sizes.
4. ONLY after verification succeeds (and only with `--prune`), deletes archived
   rows from D1 and archived spillover/audio objects from R2.

Usage:
    python scripts/archive_cloudflare.py --auto --prune
    python scripts/archive_cloudflare.py --prune
    python scripts/archive_cloudflare.py --setup-db dessq-telemetry
    python scripts/archive_cloudflare.py --clear-r2-expiration
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR / "src") not in sys.path:
    sys.path.insert(0, str(ROOT_DIR / "src"))

from dessq.config import Settings, get_settings  # noqa: E402
from dessq.observability.cloudflare_d1 import (  # noqa: E402
    INDEX_DDLS,
    SPAN_COLUMNS,
    SPANS_DDL,
    SPILLOVER_PREFIX,
    TRACE_COLUMNS,
    TRACES_DDL,
    VOICE_COLUMNS,
    VOICE_RECORDINGS_DDL,
    CloudflareD1Client,
    delete_traces_by_ids,
    ensure_d1_schema,
)
from dessq.voice.r2_store import CloudflareR2Client  # noqa: E402

DEFAULT_ARCHIVE_ROOT = ROOT_DIR / "archives"
ARCHIVE_MAX_AGE_DAYS = 7


def assert_within_repo_root(target: Path, *, repo_root: Path | None = None) -> Path:
    """Strictly reject any archive destination outside the Dessq repository root."""
    root = (repo_root or ROOT_DIR).resolve()
    resolved = Path(target).resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(f"Archive path must stay inside '{root}', got '{resolved}'")
    return resolved


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> tuple[int, str]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
    return len(rows), _sha256_file(path)


def _read_index(out_root: Path) -> dict[str, Any]:
    idx_path = out_root / "index.json"
    if not idx_path.is_file():
        return {"archives": []}
    try:
        data = json.loads(idx_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("archives"), list):
            return data
    except Exception:  # noqa: BLE001
        pass
    return {"archives": []}


def _render_index_markdown(index_data: dict[str, Any]) -> str:
    lines = [
        "# Dessq Archive Index",
        "",
        "Agent-readable, uncompressed snapshots of Cloudflare D1 telemetry and R2 voice audio.",
        "",
        "| Run ID | Cutoff (UTC) | Traces | Spans | Voice | R2 Files | R2 MB | Verified | Pruned | Path |",
        "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | :---: | :---: | :--- |",
    ]
    for entry in reversed(index_data.get("archives", [])):
        counts = entry.get("counts", {})
        lines.append(
            f"| `{entry.get('run_id', '')}` | `{entry.get('cutoff_utc', '')}` | "
            f"{counts.get('traces', 0)} | {counts.get('spans', 0)} | {counts.get('voice_recordings', 0)} | "
            f"{entry.get('r2_files', 0)} | {entry.get('r2_mb', 0.0):.2f} | "
            f"{'yes' if entry.get('verified') else 'no'} | {'yes' if entry.get('pruned') else 'no'} | "
            f"`{entry.get('relative_path', '')}` |"
        )
    lines.append("")
    return "\n".join(lines)


def _build_archive_sqlite(
    db_path: Path,
    *,
    traces: list[dict[str, Any]],
    spans: list[dict[str, Any]],
    voice_rows: list[dict[str, Any]],
) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(db_path))) as conn:
        conn.execute(TRACES_DDL)
        conn.execute(SPANS_DDL)
        conn.execute(VOICE_RECORDINGS_DDL)
        for idx in INDEX_DDLS:
            conn.execute(idx)
        for table, cols, rows in (
            ("traces", TRACE_COLUMNS, traces),
            ("spans", SPAN_COLUMNS, spans),
            ("voice_recordings", VOICE_COLUMNS, voice_rows),
        ):
            if not rows:
                continue
            ph = ", ".join("?" for _ in cols)
            col_sql = ", ".join(cols)
            conn.executemany(
                f"INSERT OR REPLACE INTO {table} ({col_sql}) VALUES ({ph})",
                [[row.get(c) for c in cols] for row in rows],
            )
        conn.commit()


def verify_staged_archive(
    stage_dir: Path,
    *,
    expected_counts: dict[str, int],
    jsonl_digests: dict[str, str],
    r2_files: list[dict[str, Any]],
) -> None:
    """Verify SQLite counts, JSONL checksums/line counts, and R2 byte sizes before pruning."""
    db_path = stage_dir / "d1" / "archive.sqlite"
    if not db_path.is_file():
        raise RuntimeError("Verification failed: missing d1/archive.sqlite")
    with closing(sqlite3.connect(str(db_path))) as conn:
        for table in ("traces", "spans", "voice_recordings"):
            actual = int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            expected = int(expected_counts[table])
            if actual != expected:
                raise RuntimeError(
                    f"Verification failed: SQLite '{table}' count mismatch (actual={actual}, expected={expected})"
                )

    for table in ("traces", "spans", "voice_recordings"):
        filename = f"{table}.jsonl"
        jpath = stage_dir / "d1" / filename
        if not jpath.is_file():
            raise RuntimeError(f"Verification failed: missing d1/{filename}")
        if _sha256_file(jpath) != jsonl_digests[filename]:
            raise RuntimeError(f"Verification failed: checksum mismatch on d1/{filename}")
        line_count = 0
        with jpath.open("r", encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    json.loads(line)
                    line_count += 1
        if line_count != int(expected_counts[table]):
            raise RuntimeError(
                f"Verification failed: JSONL '{filename}' count mismatch "
                f"(actual={line_count}, expected={expected_counts[table]})"
            )

    for item in r2_files:
        fpath = stage_dir / item["local_path"]
        if not fpath.is_file():
            raise RuntimeError(f"Verification failed: missing R2 file '{item['local_path']}'")
        actual_size = fpath.stat().st_size
        if actual_size != int(item["size"]):
            raise RuntimeError(
                f"Verification failed: size mismatch on '{item['local_path']}' "
                f"(actual={actual_size}, expected={item['size']})"
            )


def should_run_auto_archive(
    *,
    settings: Settings,
    d1: CloudflareD1Client,
    r2: CloudflareR2Client | None,
    out_root: Path,
) -> tuple[bool, list[str]]:
    """Return (should_run, reasons) checking D1 MB, R2 GB, spillover presence, and 7-day age."""
    reasons: list[str] = []
    info = d1.get_database_info()
    d1_mb = int(info.get("file_size", 0)) / (1024 * 1024)
    if d1_mb >= settings.cf_archive_d1_threshold_mb:
        reasons.append(f"d1_size={d1_mb:.1f}MB>={settings.cf_archive_d1_threshold_mb}MB")

    if r2 is not None:
        objs = r2.list_objects()
        total_gb = sum(int(o["size"]) for o in objs) / (1024 * 1024 * 1024)
        if total_gb >= settings.cf_archive_r2_threshold_gb:
            reasons.append(f"r2_size={total_gb:.2f}GB>={settings.cf_archive_r2_threshold_gb}GB")
        if any(str(o["key"]).startswith(SPILLOVER_PREFIX) for o in objs):
            reasons.append("spillover_present")

    idx = _read_index(out_root)
    archives = idx.get("archives") or []
    if not archives:
        reasons.append("no_prior_archive")
    else:
        last_ts = str(archives[-1].get("created_at") or "")
        if last_ts:
            last_dt = datetime.fromisoformat(last_ts.replace("Z", "+00:00"))
            age_days = (datetime.now(UTC) - last_dt).total_seconds() / 86400.0
            if age_days >= ARCHIVE_MAX_AGE_DAYS:
                reasons.append(f"age_days={age_days:.1f}>={ARCHIVE_MAX_AGE_DAYS}")

    return bool(reasons), reasons


def run_archive(
    *,
    d1: CloudflareD1Client,
    r2: CloudflareR2Client | None,
    out_root: Path,
    prune: bool = False,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Download, stage, verify, finalize, and optionally prune Cloudflare D1 + R2."""
    safe_root = assert_within_repo_root(out_root, repo_root=repo_root)
    safe_root.mkdir(parents=True, exist_ok=True)

    now = datetime.now(UTC)
    run_id = now.strftime("%Y-%m-%dT%H-%M-%SZ")
    cutoff_utc = now.isoformat()
    stage_dir = safe_root / f".staging_{run_id}"
    final_dir = safe_root / run_id
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True, exist_ok=True)

    try:
        # 1. Fetch D1 rows <= cutoff_utc
        traces = d1.query(
            f"SELECT {', '.join(TRACE_COLUMNS)} FROM traces WHERE created_at <= ? ORDER BY created_at ASC",
            [cutoff_utc],
        )
        trace_ids = [str(r["trace_id"]) for r in traces if r.get("trace_id")]
        spans: list[dict[str, Any]] = []
        voice_rows: list[dict[str, Any]] = []
        for i in range(0, len(trace_ids), 50):
            chunk = trace_ids[i : i + 50]
            ph = ", ".join("?" for _ in chunk)
            spans.extend(
                d1.query(
                    f"SELECT {', '.join(SPAN_COLUMNS)} FROM spans WHERE trace_id IN ({ph})",
                    chunk,
                )
            )
            voice_rows.extend(
                d1.query(
                    f"SELECT {', '.join(VOICE_COLUMNS)} FROM voice_recordings WHERE trace_id IN ({ph})",
                    chunk,
                )
            )

        # 2. Download R2 objects + merge spillover NDJSON batches
        r2_files: list[dict[str, Any]] = []
        spillover_keys: list[str] = []
        voice_keys: list[str] = []
        if r2 is not None:
            objs = r2.list_objects()
            for obj in objs:
                key = str(obj["key"])
                data = r2.get_bytes(key)
                if key.startswith(SPILLOVER_PREFIX):
                    local_rel = Path("r2") / "spillover" / Path(key).name
                    spillover_keys.append(key)
                    for raw_line in data.decode("utf-8").splitlines():
                        if not raw_line.strip():
                            continue
                        rec = json.loads(raw_line)
                        tbl = rec.get("table")
                        row = rec.get("row")
                        if not isinstance(row, dict):
                            continue
                        if tbl == "traces":
                            traces.append(row)
                        elif tbl == "spans":
                            spans.append(row)
                        elif tbl == "voice_recordings":
                            voice_rows.append(row)
                else:
                    local_rel = Path("r2") / key
                    voice_keys.append(key)
                dest = stage_dir / local_rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                r2_files.append(
                    {
                        "key": key,
                        "local_path": local_rel.as_posix(),
                        "size": len(data),
                        "sha256": hashlib.sha256(data).hexdigest(),
                    }
                )

        # Deduplicate merged rows by primary key
        traces_map = {str(r["trace_id"]): r for r in traces if r.get("trace_id")}
        spans_map = {str(r["span_id"]): r for r in spans if r.get("span_id")}
        voice_map = {str(r["recording_id"]): r for r in voice_rows if r.get("recording_id")}
        traces_list = list(traces_map.values())
        spans_list = list(spans_map.values())
        voice_list = list(voice_map.values())

        # 3. Write JSONL + SQLite
        jsonl_digests: dict[str, str] = {}
        _, jsonl_digests["traces.jsonl"] = _write_jsonl(stage_dir / "d1" / "traces.jsonl", traces_list)
        _, jsonl_digests["spans.jsonl"] = _write_jsonl(stage_dir / "d1" / "spans.jsonl", spans_list)
        _, jsonl_digests["voice_recordings.jsonl"] = _write_jsonl(
            stage_dir / "d1" / "voice_recordings.jsonl", voice_list
        )
        _build_archive_sqlite(
            stage_dir / "d1" / "archive.sqlite",
            traces=traces_list,
            spans=spans_list,
            voice_rows=voice_list,
        )

        counts = {
            "traces": len(traces_list),
            "spans": len(spans_list),
            "voice_recordings": len(voice_list),
        }

        # 4. Strict verify-before-prune gate
        verify_staged_archive(
            stage_dir,
            expected_counts=counts,
            jsonl_digests=jsonl_digests,
            r2_files=r2_files,
        )

        # 5. Move staged snapshot into final directory BEFORE deleting anything remotely
        manifest: dict[str, Any] = {
            "run_id": run_id,
            "created_at": cutoff_utc,
            "cutoff_utc": cutoff_utc,
            "verified": True,
            "counts": counts,
            "jsonl_sha256": jsonl_digests,
            "r2": {
                "file_count": len(r2_files),
                "total_bytes": sum(int(f["size"]) for f in r2_files),
                "spillover_batches": len(spillover_keys),
                "files": r2_files,
            },
            "prune": {"executed": False},
        }
        (stage_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        stage_dir.rename(final_dir)

        # 6. Prune ONLY after local archive is finalized and verified
        if prune:
            deleted_d1 = delete_traces_by_ids(d1, trace_ids)
            r2_deleted = 0
            if r2 is not None:
                for key in spillover_keys + voice_keys:
                    r2.delete_object(key)
                    r2_deleted += 1
            info_after = d1.get_database_info()
            manifest["prune"] = {
                "executed": True,
                "d1_deleted": deleted_d1,
                "r2_deleted": r2_deleted,
                "d1_file_size_after_bytes": int(info_after.get("file_size", 0)),
            }
            (final_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        summary_lines = [
            f"# Dessq Archive Snapshot `{run_id}`",
            "",
            f"- **Cutoff (UTC):** `{cutoff_utc}`",
            "- **Verified:** `YES`",
            f"- **Pruned Cloudflare:** `{'YES' if manifest['prune']['executed'] else 'NO'}`",
            f"- **Counts:** traces={counts['traces']}, spans={counts['spans']}, voice_recordings={counts['voice_recordings']}",
            f"- **R2 Objects:** {len(r2_files)} ({manifest['r2']['total_bytes'] / (1024 * 1024):.2f} MB)",
            "",
        ]
        (final_dir / "SUMMARY.md").write_text("\n".join(summary_lines), encoding="utf-8")

        # Update rolling index
        index_data = _read_index(safe_root)
        index_data["archives"].append(
            {
                "run_id": run_id,
                "created_at": cutoff_utc,
                "cutoff_utc": cutoff_utc,
                "counts": counts,
                "r2_files": len(r2_files),
                "r2_mb": manifest["r2"]["total_bytes"] / (1024 * 1024),
                "verified": True,
                "pruned": manifest["prune"]["executed"],
                "relative_path": f"archives/{run_id}",
            }
        )
        (safe_root / "index.json").write_text(json.dumps(index_data, indent=2), encoding="utf-8")
        (safe_root / "INDEX.md").write_text(_render_index_markdown(index_data), encoding="utf-8")
        return manifest
    except Exception:
        if stage_dir.exists():
            shutil.rmtree(stage_dir, ignore_errors=True)
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description="Archive and safely prune Dessq Cloudflare D1/R2 data.")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_ARCHIVE_ROOT)
    parser.add_argument("--auto", action="store_true", help="Only run if thresholds or 7-day age trigger")
    parser.add_argument("--prune", action="store_true", help="Prune verified rows/objects from Cloudflare")
    parser.add_argument("--setup-db", metavar="NAME", help="Create/init D1 database schema and print ID")
    parser.add_argument(
        "--clear-r2-expiration",
        action="store_true",
        help="Replace R2 lifecycle rules with abort-incomplete-multipart only",
    )
    args = parser.parse_args()

    settings = get_settings()
    if args.setup_db:
        if not (settings.cloudflare_account_id and settings.resolved_d1_api_token):
            print("ERROR: Set CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_D1_API_TOKEN (or CLOUDFLARE_API_TOKEN).", file=sys.stderr)
            return 1
        admin = CloudflareD1Client(
            account_id=settings.cloudflare_account_id,
            api_token=settings.resolved_d1_api_token,
        )
        existing = [d for d in admin.list_databases() if d.get("name") == args.setup_db]
        db = existing[0] if existing else admin.create_database(args.setup_db)
        db_id = str(db.get("uuid") or db.get("id") or "")
        if not db_id:
            print("ERROR: Cloudflare did not return a database ID.", file=sys.stderr)
            return 1
        target = CloudflareD1Client(
            account_id=settings.cloudflare_account_id,
            api_token=settings.resolved_d1_api_token,
            database_id=db_id,
        )
        ensure_d1_schema(target)
        print(f"D1 database ready: name={args.setup_db} id={db_id}")
        return 0

    if args.clear_r2_expiration:
        if not settings.cf_r2_enabled:
            print("ERROR: Cloudflare R2 credentials are not configured.", file=sys.stderr)
            return 1
        r2_setup = CloudflareR2Client(
            endpoint_url=settings.resolved_r2_endpoint,
            bucket=settings.cloudflare_r2_bucket,
            access_key_id=settings.cloudflare_r2_access_key_id.get_secret_value(),
            secret_access_key=settings.cloudflare_r2_secret_access_key.get_secret_value(),
            region=settings.cloudflare_r2_region,
            timeout_s=settings.cf_r2_timeout_s,
        )
        r2_setup.put_abort_multipart_only_lifecycle(abort_days=1)
        print(f"R2 lifecycle updated (multipart cleanup only) for bucket={settings.cloudflare_r2_bucket}")
        return 0

    if not settings.cf_d1_enabled:
        print("Skipped: Cloudflare D1 is not configured.")
        return 0

    d1 = CloudflareD1Client(
        account_id=settings.cloudflare_account_id,
        api_token=settings.resolved_d1_api_token,
        database_id=settings.cloudflare_d1_database_id,
        timeout_s=settings.cf_d1_timeout_s,
    )
    r2 = (
        CloudflareR2Client(
            endpoint_url=settings.resolved_r2_endpoint,
            bucket=settings.cloudflare_r2_bucket,
            access_key_id=settings.cloudflare_r2_access_key_id.get_secret_value(),
            secret_access_key=settings.cloudflare_r2_secret_access_key.get_secret_value(),
            region=settings.cloudflare_r2_region,
            timeout_s=settings.cf_r2_timeout_s,
        )
        if settings.cf_r2_enabled
        else None
    )

    if args.auto:
        should_run, reasons = should_run_auto_archive(
            settings=settings, d1=d1, r2=r2, out_root=args.out_dir
        )
        if not should_run:
            print("Skipped (below_thresholds)")
            return 0
        print(f"Auto-archive triggered: {', '.join(reasons)}")

    manifest = run_archive(d1=d1, r2=r2, out_root=args.out_dir, prune=args.prune)
    print(
        f"Archive complete: run_id={manifest['run_id']} "
        f"counts={manifest['counts']} r2_files={manifest['r2']['file_count']} "
        f"pruned={manifest['prune']['executed']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
