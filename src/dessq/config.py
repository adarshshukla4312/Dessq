"""Typed application settings loaded from environment variables and .env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central runtime configuration for Dessq services."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Runtime
    app_env: str = "development"
    log_level: str = "INFO"
    log_dir: Path = Path("./logs")
    voice_recordings_dir: Path = Path("./data/voice_recordings")
    policies_dir: Path = Path("./data/policies")

    # PostgreSQL (application read-write + pgvector + observability)
    database_url: str = "postgresql://dessq_app:dessq_app_dev@localhost:5432/dessq"
    # PostgreSQL (strict read-only role used only by MCP server)
    mcp_database_url: str = "postgresql://dessq_mcp_ro:dessq_mcp_ro_dev@localhost:5432/dessq"

    # FastMCP server
    mcp_server_host: str = "0.0.0.0"
    mcp_server_port: int = 8001
    mcp_server_url: str = "http://localhost:8001/mcp"

    # Decision model provider
    decision_provider: Literal["drex", "gemini", "sarvam_prism"] = "gemini"
    nace_api_key: SecretStr = Field(default=SecretStr(""))
    nace_base_url: str = "https://console.nace.ai"
    drex_model: str = "drex-max-v2.5"
    gemini_api_key: SecretStr = Field(default=SecretStr(""))
    google_ai_studio_api: SecretStr = Field(default=SecretStr(""))
    gemini_base_url: str = "https://generativelanguage.googleapis.com"
    gemini_decision_model: str = "gemini-decision-2"
    sarvam_decision_model: str = "sarvam-prism"

    # Calibrated guardrail & routing thresholds
    guard_injection_threshold: float = 0.75
    guard_tool_abuse_threshold: float = 0.75
    guard_out_of_scope_threshold: float = 0.65
    guard_answerability_threshold: float = 0.45
    guard_complexity_score_threshold: float = 1.5
    guard_pii_gliner_trigger_threshold: float = 0.25
    guard_pii_audit_threshold: float = 0.60
    guard_leak_audit_threshold: float = 0.60

    # Sarvam AI dual-model LLM router & embeddings
    sarvam_api_key: SecretStr = Field(default=SecretStr(""))
    sarvam_base_url: str = "https://api.sarvam.ai/v2"
    sarvam_fast_model: str = "sarvam-105b-conversations"
    sarvam_complex_model: str = "deepseekv4.1-flash-1214"
    sarvam_embedding_model: str = "embeddinggemma-2"
    sarvam_embedding_dim: int = 768

    # Deepgram voice pipeline
    deepgram_api_key: SecretStr = Field(default=SecretStr(""))
    deepgram_base_url: str = "https://api.deepgram.com"
    deepgram_stt_model: str = "nova-3"
    deepgram_tts_model: str = "aura-2-thalia-en"
    deepgram_tts_max_chars: int = 1800

    # Stage-0 local ONNX prompt injection guard (runs BEFORE Drex & LLM)
    prompt_guard_enabled: bool = True
    prompt_guard_model: str = "gravitee-io/Llama-Prompt-Guard-2-22M-onnx"
    prompt_guard_onnx_file: str = "model.quant.onnx"
    prompt_guard_block_threshold: float = 0.85

    # Local zero-regex neural PII redactor (fast_gliner Rust ONNX)
    pii_gliner_model: str = "onnx-community/gliner_multi_pii-v1"
    pii_gliner_onnx_file: str = "onnx/model_fp16.onnx"
    pii_gliner_threshold: float = 0.45
    pii_gliner_strict_threshold: float = 0.25

    # Optional monday.com external ticket sync
    monday_api_key: SecretStr = Field(default=SecretStr(""))
    monday_board_id: str = ""
    monday_api_url: str = "https://api.monday.com/v2"

    # Optional LangSmith tracing (complements local Postgres waterfall; client-side PII-anonymized)
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr = Field(default=SecretStr(""))
    langsmith_project: str = "dessq-helpdesk"
    langsmith_endpoint: str = "https://api.smith.langchain.com"
    langsmith_scrub_pii: bool = True

    # Optional Cloudflare D1 (unified traces/spans) + R2 (voice audio + D1 spillover)
    # Disabled automatically until credentials are configured.
    cloudflare_account_id: str = ""
    cloudflare_api_token: SecretStr = Field(default=SecretStr(""))
    cloudflare_d1_database_id: str = ""
    cloudflare_d1_api_token: SecretStr = Field(default=SecretStr(""))
    cloudflare_r2_bucket: str = "dessq-voice"
    cloudflare_r2_access_key_id: SecretStr = Field(default=SecretStr(""))
    cloudflare_r2_secret_access_key: SecretStr = Field(default=SecretStr(""))
    cloudflare_r2_endpoint: str = ""
    cloudflare_r2_region: str = "auto"
    cf_voice_prefix: str = "voice"
    cf_d1_timeout_s: float = 8.0
    cf_r2_timeout_s: float = 10.0
    cf_d1_max_traces: int = 10000
    cf_d1_spillover_mb: float = 400.0
    cf_archive_d1_threshold_mb: float = 325.0
    cf_archive_r2_threshold_gb: float = 6.5
    cf_scrub_pii: bool = True

    # HTTP server
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: str = "http://localhost:3000,http://localhost:5173,http://127.0.0.1:5173"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def monday_enabled(self) -> bool:
        return bool(self.monday_api_key.get_secret_value().strip() and self.monday_board_id.strip())

    @property
    def resolved_gemini_api_key(self) -> str:
        return (
            self.gemini_api_key.get_secret_value().strip()
            or self.google_ai_studio_api.get_secret_value().strip()
        )

    @property
    def active_decision_model(self) -> str:
        if self.decision_provider == "gemini":
            return self.gemini_decision_model
        if self.decision_provider == "sarvam_prism":
            return self.sarvam_decision_model
        return self.drex_model

    @property
    def langsmith_enabled(self) -> bool:
        return bool(self.langsmith_tracing and self.langsmith_api_key.get_secret_value().strip())

    @property
    def resolved_d1_api_token(self) -> str:
        return (
            self.cloudflare_d1_api_token.get_secret_value().strip()
            or self.cloudflare_api_token.get_secret_value().strip()
        )

    @property
    def cf_d1_enabled(self) -> bool:
        return bool(
            self.cloudflare_account_id.strip()
            and self.cloudflare_d1_database_id.strip()
            and self.resolved_d1_api_token
        )

    @property
    def resolved_r2_endpoint(self) -> str:
        explicit = self.cloudflare_r2_endpoint.strip().rstrip("/")
        if explicit:
            return explicit
        acct = self.cloudflare_account_id.strip()
        return f"https://{acct}.r2.cloudflarestorage.com" if acct else ""

    @property
    def cf_r2_enabled(self) -> bool:
        return bool(
            self.cloudflare_r2_bucket.strip()
            and self.cloudflare_r2_access_key_id.get_secret_value().strip()
            and self.cloudflare_r2_secret_access_key.get_secret_value().strip()
            and self.resolved_r2_endpoint
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached singleton Settings instance."""
    return Settings()
