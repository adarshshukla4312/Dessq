"""Typed error taxonomy enabling exact failure-to-component attribution."""

from __future__ import annotations

from enum import StrEnum
from typing import Any


class Component(StrEnum):
    API_GATEWAY = "api.gateway"
    VOICE_ARCHIVE = "voice.archive"
    VOICE_STT_DEEPGRAM = "voice.stt.deepgram"
    VOICE_TTS_DEEPGRAM = "voice.tts.deepgram"
    GUARDRAIL_INPUT_PROMPT_GUARD = "guardrail.input.prompt_guard"
    GUARDRAIL_INPUT_DECISION = "guardrail.input.decision"
    GUARDRAIL_RETRIEVAL_DECISION = "guardrail.retrieval.decision"
    GUARDRAIL_TOOL_DECISION = "guardrail.tool.decision"
    GUARDRAIL_OUTPUT_PII_NER = "guardrail.output.pii_ner"
    GUARDRAIL_OUTPUT_DECISION = "guardrail.output.decision"
    RAG_EMBEDDER = "rag.embedder"
    RAG_PGVECTOR = "rag.pgvector"
    MCP_CLIENT = "mcp.client"
    MCP_SERVER_POSTGRES = "mcp.server.postgres"
    AGENT_LLM_SARVAM = "agent.llm.sarvam"
    AGENT_LANGGRAPH = "agent.langgraph"
    TICKET_SERVICE = "ticket.service"
    TICKET_MONDAY = "ticket.monday"
    DB_POSTGRES = "db.postgres"


class DessqError(Exception):
    """Base structured exception attributing every failure to an exact component."""

    def __init__(
        self,
        *,
        component: Component,
        error_code: str,
        message: str,
        http_status: int = 500,
        retryable: bool = False,
        upstream_status: int | None = None,
        upstream_request_id: str | None = None,
        detail: dict[str, Any] | None = None,
        trace_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.component = component
        self.error_code = error_code
        self.message = message
        self.http_status = http_status
        self.retryable = retryable
        self.upstream_status = upstream_status
        self.upstream_request_id = upstream_request_id
        self.detail = detail or {}
        self.trace_id = trace_id

    def to_payload(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "component": self.component.value,
            "error_code": self.error_code,
            "message": self.message,
            "retryable": self.retryable,
            "upstream_status": self.upstream_status,
            "upstream_request_id": self.upstream_request_id,
            "detail": self.detail,
        }


class ConfigurationError(DessqError):
    def __init__(
        self,
        *,
        component: Component,
        error_code: str = "CONFIG_MISSING",
        message: str,
        detail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            component=component,
            error_code=error_code,
            message=message,
            http_status=500,
            retryable=False,
            detail=detail,
        )


class UpstreamProviderError(DessqError):
    def __init__(
        self,
        *,
        component: Component,
        error_code: str,
        message: str,
        upstream_status: int | None = None,
        upstream_request_id: str | None = None,
        retryable: bool = False,
        http_status: int = 502,
        detail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            component=component,
            error_code=error_code,
            message=message,
            http_status=http_status,
            retryable=retryable,
            upstream_status=upstream_status,
            upstream_request_id=upstream_request_id,
            detail=detail,
        )


class GuardrailBlockedError(DessqError):
    def __init__(
        self,
        *,
        component: Component,
        error_code: str,
        message: str,
        detail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            component=component,
            error_code=error_code,
            message=message,
            http_status=403,
            retryable=False,
            detail=detail,
        )


class MCPTransportError(DessqError):
    def __init__(
        self,
        *,
        error_code: str,
        message: str,
        component: Component = Component.MCP_CLIENT,
        retryable: bool = True,
        detail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            component=component,
            error_code=error_code,
            message=message,
            http_status=502,
            retryable=retryable,
            detail=detail,
        )


class DatabaseError(DessqError):
    def __init__(
        self,
        *,
        error_code: str,
        message: str,
        component: Component = Component.DB_POSTGRES,
        retryable: bool = False,
        detail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            component=component,
            error_code=error_code,
            message=message,
            http_status=500,
            retryable=retryable,
            detail=detail,
        )


class VoicePipelineError(DessqError):
    def __init__(
        self,
        *,
        component: Component,
        error_code: str,
        message: str,
        http_status: int = 400,
        retryable: bool = False,
        upstream_status: int | None = None,
        upstream_request_id: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            component=component,
            error_code=error_code,
            message=message,
            http_status=http_status,
            retryable=retryable,
            upstream_status=upstream_status,
            upstream_request_id=upstream_request_id,
            detail=detail,
        )
