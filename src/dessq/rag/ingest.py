"""CLI entrypoint for idempotent policy corpus ingestion into pgvector."""

from __future__ import annotations

import argparse
import asyncio
import json

from dessq.config import get_settings
from dessq.db.pool import create_app_pool
from dessq.observability.logging import configure_logging
from dessq.observability.tracing import trace_scope
from dessq.rag.embeddings import SarvamEmbeddingProvider
from dessq.rag.store import PolicyVectorStore


async def _run(force: bool) -> dict:
    settings = get_settings()
    configure_logging(service_name="dessq-ingest", log_level=settings.log_level, log_dir=settings.log_dir)
    pool = await create_app_pool(settings.database_url)
    try:
        embedder = SarvamEmbeddingProvider(settings)
        store = PolicyVectorStore(pool, embedder)
        async with trace_scope(channel="system", query_preview="policy_ingest"):
            return await store.ingest_directory(settings.policies_dir, force=force)
    finally:
        await pool.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest Dessq HR/IT policies into pgvector.")
    parser.add_argument("--force", action="store_true", help="Re-embed and overwrite unchanged docs.")
    args = parser.parse_args()
    result = asyncio.run(_run(force=args.force))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
