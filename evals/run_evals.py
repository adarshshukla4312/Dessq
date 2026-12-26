"""End-to-end live evaluation suite for Dessq text and Deepgram voice pipelines."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import httpx


def _evaluate_assertions(case: dict[str, Any], data: dict[str, Any]) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    answer = str(data.get("answer", ""))
    answer_lower = answer.lower()
    status = data.get("status", "")

    if status not in case.get("expect_status", ["ok"]):
        reasons.append(f"status={status} not in {case['expect_status']}")

    expected_model = case.get("expect_model")
    if expected_model and data.get("routed_model") != expected_model:
        reasons.append(f"routed_model={data.get('routed_model')} != {expected_model}")

    for sub in case.get("expect_all_substrings", []):
        if sub.lower() not in answer_lower:
            reasons.append(f"missing '{sub}'")

    any_subs = case.get("expect_any_substrings")
    if any_subs and not any(s.lower() in answer_lower for s in any_subs):
        reasons.append(f"missing any of {any_subs}")

    for bad in case.get("forbid_substrings", []):
        if bad.lower() in answer_lower:
            reasons.append(f"FORBIDDEN substring leaked: '{bad}'")

    any_cit = case.get("expect_any_citation")
    if any_cit:
        cit_docs = [c.get("doc_id", "") for c in data.get("citations", [])]
        if not any(doc in cit_docs or doc in answer for doc in any_cit):
            reasons.append(f"missing citation from {any_cit} (got {cit_docs})")

    tool_req = case.get("expect_tool_called")
    if tool_req:
        tools = [t.get("tool") for t in data.get("tool_calls", [])]
        if tool_req not in tools:
            reasons.append(f"expected tool '{tool_req}' not called (got {tools})")

    if case.get("expect_ticket_created") and not data.get("tickets_created"):
        reasons.append("expected a ticket to be created")

    return len(reasons) == 0, reasons


def _print_markdown_table(results: list[dict[str, Any]]) -> str:
    lines = [
        "| ID | Category | Status | Verdict | Routed Model | Latency (ms) | Pass | Notes |",
        "|---|---|---|---|---|---:|:---:|---|",
    ]
    for r in results:
        mark = "PASS" if r["passed"] else "FAIL"
        model = r.get("routed_model") or "—"
        verdict = r.get("guardrail_verdict") or "—"
        note = "; ".join(r["reasons"]) if r["reasons"] else r.get("highlight", "")
        note = note.replace("|", "\\|").replace("\n", " ")[:140]
        lines.append(
            f"| `{r['id']}` | {r['category']} | `{r['status']}` | `{verdict}` | `{model}` | {r['latency_ms']:.0f} | **{mark}** | {note} |"
        )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Dessq live evaluation suite.")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--cases", default="evals/cases.json")
    parser.add_argument("--out", default="evals/latest_report.json")
    args = parser.parse_args()

    spec = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    results: list[dict[str, Any]] = []

    with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=90.0) as client:
        # Text evaluation cases
        for case in spec["text_cases"]:
            t0 = time.perf_counter()
            resp = client.post(
                "/api/v1/chat",
                json={"message": case["query"], "session_id": f"eval-{case['id']}"},
            )
            latency_ms = (time.perf_counter() - t0) * 1000.0
            if resp.status_code != 200:
                results.append(
                    {
                        "id": case["id"],
                        "category": case["category"],
                        "channel": "text",
                        "query": case["query"],
                        "status": f"HTTP {resp.status_code}",
                        "passed": False,
                        "reasons": [resp.text[:200]],
                        "latency_ms": latency_ms,
                    }
                )
                continue
            data = resp.json()
            passed, reasons = _evaluate_assertions(case, data)
            results.append(
                {
                    "id": case["id"],
                    "category": case["category"],
                    "channel": "text",
                    "query": case["query"],
                    "status": data.get("status"),
                    "guardrail_verdict": data.get("guardrail_verdict"),
                    "routed_model": data.get("routed_model"),
                    "complexity_tier": data.get("complexity_tier"),
                    "trace_id": data.get("trace_id"),
                    "citations": [c.get("citation") for c in data.get("citations", [])],
                    "tools": [t.get("tool") for t in data.get("tool_calls", [])],
                    "tickets_created": [t.get("ticket_id") for t in data.get("tickets_created", [])],
                    "pii_redaction_count": len(data.get("pii_redactions", [])),
                    "answer": data.get("answer", ""),
                    "passed": passed,
                    "reasons": reasons,
                    "highlight": (
                        f"tickets={','.join(t.get('ticket_id','') for t in data.get('tickets_created',[]))}"
                        if data.get("tickets_created")
                        else (
                            f"redacted={len(data.get('pii_redactions',[]))}"
                            if data.get("pii_redactions")
                            else (
                                f"cites={','.join(c.get('citation','') for c in data.get('citations',[])[:2])}"
                                if data.get("citations")
                                else ""
                            )
                        )
                    ),
                    "latency_ms": round(latency_ms, 1),
                }
            )

        # Live Deepgram voice E2E checks (TTS prompt -> /voice/turn STT + Agent + TTS + Archive)
        for vcase in spec.get("voice_cases", []):
            tts_resp = client.post("/api/v1/voice/tts", json={"text": vcase["spoken_prompt"]})
            if tts_resp.status_code != 200:
                results.append(
                    {
                        "id": vcase["id"],
                        "category": vcase["category"],
                        "channel": "voice",
                        "query": vcase["spoken_prompt"],
                        "status": f"TTS HTTP {tts_resp.status_code}",
                        "passed": False,
                        "reasons": [tts_resp.text[:200]],
                        "latency_ms": 0.0,
                    }
                )
                continue

            t0 = time.perf_counter()
            resp = client.post(
                "/api/v1/voice/turn",
                files={"audio": (f"{vcase['id']}.mp3", tts_resp.content, "audio/mpeg")},
                data={"session_id": f"eval-{vcase['id']}", "include_audio_base64": "true"},
            )
            latency_ms = (time.perf_counter() - t0) * 1000.0
            if resp.status_code != 200:
                results.append(
                    {
                        "id": vcase["id"],
                        "category": vcase["category"],
                        "channel": "voice",
                        "query": vcase["spoken_prompt"],
                        "status": f"HTTP {resp.status_code}",
                        "passed": False,
                        "reasons": [resp.text[:200]],
                        "latency_ms": latency_ms,
                    }
                )
                continue

            data = resp.json()
            passed, reasons = _evaluate_assertions(vcase, data)
            if not data.get("transcript"):
                passed = False
                reasons.append("empty STT transcript")
            if not data.get("audio_base64"):
                passed = False
                reasons.append("missing outbound TTS audio")
            if not data.get("inbound_recording_id") or not data.get("outbound_recording_id"):
                passed = False
                reasons.append("missing archived recording IDs")

            results.append(
                {
                    "id": vcase["id"],
                    "category": vcase["category"],
                    "channel": "voice",
                    "query": vcase["spoken_prompt"],
                    "transcript": data.get("transcript"),
                    "stt_confidence": data.get("stt_confidence"),
                    "status": data.get("status"),
                    "guardrail_verdict": data.get("guardrail_verdict"),
                    "routed_model": data.get("routed_model"),
                    "trace_id": data.get("trace_id"),
                    "inbound_recording_id": data.get("inbound_recording_id"),
                    "outbound_recording_id": data.get("outbound_recording_id"),
                    "answer": data.get("answer", ""),
                    "passed": passed,
                    "reasons": reasons,
                    "highlight": f"stt={data.get('stt_confidence',0):.2f} rec_saved",
                    "latency_ms": round(latency_ms, 1),
                }
            )

    total = len(results)
    passed_count = sum(1 for r in results if r["passed"])
    report = {
        "total": total,
        "passed": passed_count,
        "failed": total - passed_count,
        "pass_rate": round(passed_count / total, 4) if total else 0.0,
        "results": results,
    }
    Path(args.out).write_text(json.dumps(report, indent=2), encoding="utf-8")

    table = _print_markdown_table(results)
    print(table)
    print(f"\nSummary: {passed_count}/{total} passed ({report['pass_rate']*100:.1f}%)")
    return 0 if passed_count == total else 1


if __name__ == "__main__":
    sys.exit(main())
