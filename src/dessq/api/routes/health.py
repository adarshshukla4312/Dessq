"""System health diagnostics and idempotent RAG ingestion routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from dessq.api.schemas import IngestRequest
from dessq.observability.tracing import trace_scope

router = APIRouter(prefix="/api/v1", tags=["system"])


@router.get("/health")
async def health(request: Request) -> dict[str, Any]:
    state = request.app.state
    settings = state.settings

    checks: dict[str, Any] = {}
    overall = "healthy"

    try:
        doc_count = await state.vector_store.count_documents()
        chunk_count = await state.vector_store.count_chunks()
        checks["postgres_pgvector"] = {
            "status": "ok",
            "policy_documents": doc_count,
            "policy_chunks": chunk_count,
        }
    except Exception as exc:
        overall = "degraded"
        checks["postgres_pgvector"] = {"status": "error", "error": str(exc)}

    try:
        tools = await state.mcp_client.healthcheck()
        checks["mcp_postgres"] = {"status": "ok", "tools": tools}
    except Exception as exc:
        overall = "degraded"
        checks["mcp_postgres"] = {"status": "error", "error": str(exc)}

    checks["prompt_guard_onnx"] = {
        "status": (
            "disabled"
            if not settings.prompt_guard_enabled
            else ("ok" if state.prompt_guard.is_loaded else "warming")
        ),
        "model": settings.prompt_guard_model,
        "onnx_file": settings.prompt_guard_onnx_file,
        "block_threshold": settings.prompt_guard_block_threshold,
    }

    checks["pii_ner_gliner"] = {
        "status": "ok" if state.pii_redactor.is_loaded else "warming",
        "model": settings.pii_gliner_model,
        "onnx_file": settings.pii_gliner_onnx_file,
    }

    checks["cloudflare_d1"] = state.d1_mirror.health()
    checks["cloudflare_r2"] = state.r2_mirror.health()

    # Expose configuration booleans only — never raw credentials
    checks["providers"] = {
        "decision_provider": settings.decision_provider,
        "decision_model": settings.active_decision_model,
        "nace_key_configured": bool(settings.nace_api_key.get_secret_value().strip()),
        "gemini_key_configured": bool(settings.resolved_gemini_api_key),
        "sarvam_key_configured": bool(settings.sarvam_api_key.get_secret_value().strip()),
        "simple_model": state.agent._llm_router.fast_model_id,
        "complex_model": state.agent._llm_router.complex_model_id,
        "sarvam_embedding_model": settings.sarvam_embedding_model,
        "deepgram_key_configured": bool(settings.deepgram_api_key.get_secret_value().strip()),
        "deepgram_stt_model": settings.deepgram_stt_model,
        "deepgram_tts_model": settings.deepgram_tts_model,
        "monday_sync_enabled": settings.monday_enabled,
        "langsmith_tracing_enabled": state.langsmith_bridge.enabled,
        "langsmith_project": state.langsmith_bridge.project_name,
        "langsmith_pii_anonymizer": state.langsmith_bridge.pii_scrubbing_enabled,
    }

    return {"status": overall, "service": "dessq-backend", "checks": checks}


@router.post("/rag/ingest")
async def trigger_ingest(request: Request, payload: IngestRequest) -> dict[str, Any]:
    state = request.app.state
    async with trace_scope(channel="system", query_preview="manual_rag_ingest") as ctx:
        await state.trace_repo.start_trace(ctx)
        try:
            result = await state.vector_store.ingest_directory(
                state.settings.policies_dir, force=payload.force
            )
            return {"trace_id": ctx.trace_id, **result}
        finally:
            await state.trace_repo.save_trace(ctx)
