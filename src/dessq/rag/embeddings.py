"""Embedding provider abstraction with Sarvam AI embeddinggemma-2 implementation."""

from __future__ import annotations

import asyncio
from typing import Protocol

import httpx

from dessq.config import Settings
from dessq.errors import Component, ConfigurationError, UpstreamProviderError
from dessq.observability.tracing import trace_span


class EmbeddingProvider(Protocol):
    dimensions: int
    model: str

    async def embed_documents(self, items: list[tuple[str, str]]) -> list[list[float]]:
        """Embed (title, text) document pairs."""
        ...

    async def embed_query(self, query: str) -> list[float]:
        """Embed a search query string."""
        ...


class SarvamEmbeddingProvider:
    """Sarvam Token Factory embeddinggemma-2 (768-dim unit-normalized vectors)."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        api_key = settings.sarvam_api_key.get_secret_value().strip()
        if not api_key:
            raise ConfigurationError(
                component=Component.RAG_EMBEDDER,
                error_code="SARVAM_API_KEY_MISSING",
                message="SARVAM_API_KEY is required for embeddinggemma-2.",
            )
        self._api_key = api_key
        self._base_url = settings.sarvam_base_url.rstrip("/")
        self.model = settings.sarvam_embedding_model
        self.dimensions = settings.sarvam_embedding_dim
        self._external_client = client

    async def _post_embeddings(self, texts: list[str], *, mode: str) -> list[list[float]]:
        url = f"{self._base_url}/embeddings"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "input": texts,
            "encoding_format": "float",
        }

        async with trace_span(
            Component.RAG_EMBEDDER,
            f"embed_{mode}",
            {"model": self.model, "batch_size": len(texts), "dimensions": self.dimensions},
        ) as span:
            client = self._external_client or httpx.AsyncClient(timeout=30.0)
            try:
                last_exc: Exception | None = None
                for attempt in range(3):
                    try:
                        resp = await client.post(url, headers=headers, json=payload)
                    except httpx.HTTPError as exc:
                        last_exc = exc
                        if attempt < 2:
                            await asyncio.sleep(0.5 * (2**attempt))
                            continue
                        raise UpstreamProviderError(
                            component=Component.RAG_EMBEDDER,
                            error_code="SARVAM_EMBED_NETWORK_ERROR",
                            message=f"Sarvam embeddings request failed: {type(exc).__name__}",
                            retryable=True,
                            detail={"reason": str(exc)},
                        ) from exc

                    req_id = resp.headers.get("x-request-id") or resp.headers.get("request-id")
                    span.upstream_status = resp.status_code
                    span.upstream_request_id = req_id

                    if resp.status_code in (429, 502, 503, 504) and attempt < 2:
                        await asyncio.sleep(0.6 * (2**attempt))
                        continue
                    if resp.status_code >= 400:
                        raise UpstreamProviderError(
                            component=Component.RAG_EMBEDDER,
                            error_code="SARVAM_EMBED_HTTP_ERROR",
                            message=f"Sarvam embeddings returned HTTP {resp.status_code}",
                            upstream_status=resp.status_code,
                            upstream_request_id=req_id,
                            retryable=resp.status_code in (429, 502, 503, 504),
                            detail={"body_preview": resp.text[:300]},
                        )

                    body = resp.json()
                    data = sorted(body.get("data", []), key=lambda item: item.get("index", 0))
                    vectors = [item["embedding"] for item in data]
                    if len(vectors) != len(texts):
                        raise UpstreamProviderError(
                            component=Component.RAG_EMBEDDER,
                            error_code="SARVAM_EMBED_COUNT_MISMATCH",
                            message=f"Expected {len(texts)} embeddings, received {len(vectors)}",
                            upstream_status=resp.status_code,
                            upstream_request_id=req_id,
                        )
                    if vectors and len(vectors[0]) != self.dimensions:
                        raise UpstreamProviderError(
                            component=Component.RAG_EMBEDDER,
                            error_code="SARVAM_EMBED_DIM_MISMATCH",
                            message=(
                                f"Expected dimension {self.dimensions}, got {len(vectors[0])}"
                            ),
                            upstream_status=resp.status_code,
                            upstream_request_id=req_id,
                        )
                    usage = body.get("usage", {})
                    if usage:
                        span.attributes["prompt_tokens"] = usage.get("prompt_tokens")
                    return vectors

                raise UpstreamProviderError(
                    component=Component.RAG_EMBEDDER,
                    error_code="SARVAM_EMBED_RETRY_EXHAUSTED",
                    message=f"Sarvam embeddings exhausted retries: {last_exc}",
                    retryable=True,
                )
            finally:
                if self._external_client is None:
                    await client.aclose()

    async def embed_documents(self, items: list[tuple[str, str]]) -> list[list[float]]:
        if not items:
            return []
        # Official EmbeddingGemma-2 document task prefix per Sarvam model catalog
        formatted = [f"title: {title} | text: {text}" for title, text in items]
        vectors: list[list[float]] = []
        batch_size = 16
        for start in range(0, len(formatted), batch_size):
            batch = formatted[start : start + batch_size]
            vectors.extend(await self._post_embeddings(batch, mode="documents"))
        return vectors

    async def embed_query(self, query: str) -> list[float]:
        # Official EmbeddingGemma-2 query task prefix per Sarvam model catalog
        formatted = [f"task: search result | query: {query}"]
        return (await self._post_embeddings(formatted, mode="query"))[0]
