"""FastAPI application entrypoint wiring Dessq services, middleware, and error handlers."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from dessq.agent.graph import HelpdeskAgent
from dessq.api.routes import chat, health, tickets, traces, voice
from dessq.config import get_settings
from dessq.db.pool import create_app_pool
from dessq.decisions.factory import create_decision_provider
from dessq.errors import DessqError
from dessq.guardrails.input_guard import InputGuardAndRouter
from dessq.guardrails.pii_redactor import NeuralPIIRedactor
from dessq.guardrails.prompt_guard import LocalPromptGuard
from dessq.guardrails.retrieval_guard import RetrievalGuardAndReranker
from dessq.guardrails.tool_guard import ToolCallGuard
from dessq.llm.router import SarvamLLMRouter
from dessq.mcp.client import DessqMCPClient
from dessq.observability.cloudflare_d1 import CloudflareD1Mirror
from dessq.observability.langsmith_bridge import LangSmithBridge
from dessq.observability.logging import configure_logging, get_logger
from dessq.observability.tracing import TraceRepository, get_current_trace_id, trace_scope
from dessq.rag.embeddings import SarvamEmbeddingProvider
from dessq.rag.store import PolicyVectorStore
from dessq.tickets.service import TicketService
from dessq.voice.archive import VoiceArchiveService
from dessq.voice.deepgram import DeepgramVoiceClient
from dessq.voice.pipeline import VoicePipeline
from dessq.voice.r2_store import VoiceR2Mirror


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(
        service_name="dessq-backend",
        log_level=settings.log_level,
        log_dir=settings.log_dir,
        log_filename="backend.jsonl",
    )
    logger = get_logger("dessq.api")

    http_client = httpx.AsyncClient(
        timeout=30.0,
        limits=httpx.Limits(max_keepalive_connections=20, max_connections=40),
    )
    pool = await create_app_pool(settings.database_url)
    r2_mirror = VoiceR2Mirror.from_settings(settings)
    d1_mirror = CloudflareD1Mirror.from_settings(settings, r2_client=r2_mirror.client)
    trace_repo = TraceRepository(pool, d1_mirror=d1_mirror)
    embedder = SarvamEmbeddingProvider(settings, client=http_client)
    vector_store = PolicyVectorStore(pool, embedder)
    decision_provider = create_decision_provider(settings, client=http_client)
    prompt_guard = LocalPromptGuard(settings)
    input_guard = InputGuardAndRouter(decision_provider, settings, prompt_guard=prompt_guard)
    retrieval_guard = RetrievalGuardAndReranker(decision_provider, settings)
    tool_guard = ToolCallGuard(
        decision_provider, block_threshold=settings.guard_tool_abuse_threshold
    )
    pii_redactor = NeuralPIIRedactor(settings, decision_provider=decision_provider)
    langsmith_bridge = LangSmithBridge(settings, pii_redactor=pii_redactor)
    mcp_client = DessqMCPClient(settings.mcp_server_url, tool_guard)
    ticket_service = TicketService(pool, settings)
    llm_router = SarvamLLMRouter(settings, http_client=http_client)
    agent = HelpdeskAgent(
        input_guard=input_guard,
        retrieval_guard=retrieval_guard,
        tool_guard=tool_guard,
        pii_redactor=pii_redactor,
        vector_store=vector_store,
        mcp_client=mcp_client,
        ticket_service=ticket_service,
        llm_router=llm_router,
        langsmith_bridge=langsmith_bridge,
    )
    deepgram = DeepgramVoiceClient(settings)
    voice_archive = VoiceArchiveService(
        pool,
        settings.voice_recordings_dir,
        r2_mirror=r2_mirror,
        d1_mirror=d1_mirror,
    )
    voice_pipeline = VoicePipeline(deepgram=deepgram, archive=voice_archive, agent=agent)

    # Warm up local ONNX models and MCP tool schema cache to avoid cold-start overhead
    await prompt_guard.warmup()
    await pii_redactor.warmup()
    try:
        await mcp_client.warmup()
    except Exception as exc:
        logger.warning("startup_mcp_warmup_failed", error=str(exc))

    # Idempotent policy bootstrap on fresh database volumes
    try:
        chunk_count = await vector_store.count_chunks()
        if chunk_count == 0:
            async with trace_scope(channel="system", query_preview="startup_policy_ingest") as ctx:
                await trace_repo.start_trace(ctx)
                stats = await vector_store.ingest_directory(settings.policies_dir, force=False)
                await trace_repo.save_trace(ctx)
                logger.info("startup_ingest_completed", **stats)
    except Exception as exc:
        logger.error("startup_ingest_failed", error=str(exc))

    app.state.settings = settings
    app.state.http_client = http_client
    app.state.pool = pool
    app.state.trace_repo = trace_repo
    app.state.vector_store = vector_store
    app.state.decision_provider = decision_provider
    app.state.prompt_guard = prompt_guard
    app.state.pii_redactor = pii_redactor
    app.state.langsmith_bridge = langsmith_bridge
    app.state.d1_mirror = d1_mirror
    app.state.r2_mirror = r2_mirror
    app.state.mcp_client = mcp_client
    app.state.ticket_service = ticket_service
    app.state.llm_router = llm_router
    app.state.agent = agent
    app.state.deepgram = deepgram
    app.state.voice_archive = voice_archive
    app.state.voice_pipeline = voice_pipeline

    logger.info(
        "dessq_backend_ready",
        decision_provider=settings.decision_provider,
        decision_model=settings.active_decision_model,
        fast_model=settings.sarvam_fast_model,
        complex_model=settings.sarvam_complex_model,
    )
    try:
        yield
    finally:
        d1_mirror.close()
        r2_mirror.close()
        await http_client.aclose()
        await pool.close()
        logger.info("dessq_backend_stopped")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Dessq HR & IT Helpdesk Agent API",
        version="0.1.0",
        description=(
            "Enterprise HR & IT helpdesk agent powered by calibrated decision-model guardrails, "
            "hybrid pgvector retrieval, read-only PostgreSQL MCP tooling, local neural PII redaction, "
            "dual-model Sarvam AI routing, and Deepgram voice pipelines with end-to-end trace attribution."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Trace-Id"],
    )

    @app.middleware("http")
    async def attach_trace_header(request: Request, call_next):
        response = await call_next(request)
        active = get_current_trace_id()
        if active and "X-Trace-Id" not in response.headers:
            response.headers["X-Trace-Id"] = active
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
        return response

    @app.exception_handler(DessqError)
    async def dessq_error_handler(_request: Request, exc: DessqError) -> JSONResponse:
        headers = {"X-Trace-Id": exc.trace_id} if exc.trace_id else {}
        return JSONResponse(status_code=exc.http_status, content=exc.to_payload(), headers=headers)

    app.include_router(health.router)
    app.include_router(chat.router)
    app.include_router(voice.router)
    app.include_router(tickets.router)
    app.include_router(traces.router)
    return app


app = create_app()
