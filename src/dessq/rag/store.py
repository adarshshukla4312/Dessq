"""PostgreSQL pgvector HNSW + tsvector Reciprocal Rank Fusion hybrid store."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from psycopg_pool import AsyncConnectionPool

from dessq.errors import Component, DatabaseError
from dessq.observability.logging import get_logger
from dessq.observability.tracing import sql_trace_comment, trace_span
from dessq.rag.chunker import chunk_policy_document, load_policy_document
from dessq.rag.embeddings import EmbeddingProvider

logger = get_logger("dessq.rag.store")


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    doc_id: str
    title: str
    category: str
    section_code: str
    section_heading: str
    content: str
    cosine_similarity: float
    lexical_rank: float
    rrf_score: float
    rerank_score: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "title": self.title,
            "category": self.category,
            "section_code": self.section_code,
            "section_heading": self.section_heading,
            "content": self.content,
            "cosine_similarity": round(self.cosine_similarity, 4),
            "lexical_rank": round(self.lexical_rank, 4),
            "rrf_score": round(self.rrf_score, 5),
            "rerank_score": round(self.rerank_score, 4) if self.rerank_score is not None else None,
        }


class PolicyVectorStore:
    """Manages idempotent ingestion and hybrid HNSW+FTS retrieval in rag.* tables."""

    def __init__(self, pool: AsyncConnectionPool, embedder: EmbeddingProvider) -> None:
        self._pool = pool
        self._embedder = embedder

    async def count_chunks(self) -> int:
        async with self._pool.connection() as conn:
            cur = await conn.execute(sql_trace_comment() + "SELECT count(*) FROM rag.policy_chunks")
            row = await cur.fetchone()
            return int(row[0]) if row else 0

    async def count_documents(self) -> int:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                sql_trace_comment() + "SELECT count(*) FROM rag.policy_documents"
            )
            row = await cur.fetchone()
            return int(row[0]) if row else 0

    async def ingest_directory(self, policies_dir: Path, *, force: bool = False) -> dict[str, Any]:
        """Idempotently ingest all Markdown policies from policies_dir."""
        files = sorted(policies_dir.glob("*.md"))
        if not files:
            raise DatabaseError(
                component=Component.RAG_PGVECTOR,
                error_code="POLICY_DIR_EMPTY",
                message=f"No policy markdown files found in {policies_dir}",
            )

        stats: dict[str, Any] = {
            "files_found": len(files),
            "documents_ingested": 0,
            "documents_skipped": 0,
            "chunks_written": 0,
            "documents": [],
        }

        async with trace_span(
            Component.RAG_PGVECTOR,
            "ingest_directory",
            {"policies_dir": str(policies_dir), "files_found": len(files), "force": force},
        ) as span:
            async with self._pool.connection() as conn:
                cur = await conn.execute(
                    sql_trace_comment() + "SELECT doc_id, content_sha256 FROM rag.policy_documents"
                )
                existing = {row[0]: row[1] for row in await cur.fetchall()}

            for path in files:
                doc = load_policy_document(path)
                if not force and existing.get(doc.doc_id) == doc.content_sha256:
                    stats["documents_skipped"] += 1
                    stats["documents"].append({"doc_id": doc.doc_id, "status": "unchanged"})
                    continue

                chunks = chunk_policy_document(doc)
                embeddings = await self._embedder.embed_documents(
                    [(f"{doc.title} — {c.section_heading}", c.content) for c in chunks]
                )

                async with self._pool.connection() as conn:
                    async with conn.transaction():
                        await conn.execute(
                            sql_trace_comment()
                            + """
                            INSERT INTO rag.policy_documents (
                                doc_id, slug, title, category, version,
                                effective_date, owner, content_sha256, ingested_at
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now())
                            ON CONFLICT (doc_id) DO UPDATE SET
                                slug = EXCLUDED.slug,
                                title = EXCLUDED.title,
                                category = EXCLUDED.category,
                                version = EXCLUDED.version,
                                effective_date = EXCLUDED.effective_date,
                                owner = EXCLUDED.owner,
                                content_sha256 = EXCLUDED.content_sha256,
                                ingested_at = now()
                            """,
                            (
                                doc.doc_id,
                                doc.slug,
                                doc.title,
                                doc.category,
                                doc.version,
                                doc.effective_date,
                                doc.owner,
                                doc.content_sha256,
                            ),
                        )
                        await conn.execute(
                            sql_trace_comment()
                            + "DELETE FROM rag.policy_chunks WHERE doc_id = %s",
                            (doc.doc_id,),
                        )
                        for chunk, vec in zip(chunks, embeddings, strict=True):
                            await conn.execute(
                                sql_trace_comment()
                                + """
                                INSERT INTO rag.policy_chunks (
                                    chunk_id, doc_id, section_heading, section_code,
                                    chunk_index, content, token_count, embedding
                                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                                """,
                                (
                                    chunk.chunk_id,
                                    chunk.doc_id,
                                    chunk.section_heading,
                                    chunk.section_code,
                                    chunk.chunk_index,
                                    chunk.content,
                                    chunk.token_count,
                                    np.asarray(vec, dtype=np.float32),
                                ),
                            )

                stats["documents_ingested"] += 1
                stats["chunks_written"] += len(chunks)
                stats["documents"].append(
                    {"doc_id": doc.doc_id, "status": "ingested", "chunks": len(chunks)}
                )
                logger.info(
                    "policy_document_ingested",
                    component=Component.RAG_PGVECTOR.value,
                    doc_id=doc.doc_id,
                    chunks=len(chunks),
                )

            span.attributes["documents_ingested"] = stats["documents_ingested"]
            span.attributes["documents_skipped"] = stats["documents_skipped"]
            span.attributes["chunks_written"] = stats["chunks_written"]
            return stats

    async def hybrid_search(
        self,
        query: str,
        *,
        top_k: int = 6,
        category: str | None = None,
        rrf_k: int = 60,
    ) -> list[RetrievedChunk]:
        """Execute single-SQL hybrid HNSW cosine + tsvector RRF retrieval."""
        query_vec = np.asarray(await self._embedder.embed_query(query), dtype=np.float32)

        async with trace_span(
            Component.RAG_PGVECTOR,
            "hybrid_search",
            {"top_k": top_k, "category": category, "rrf_k": rrf_k},
        ) as span:
            category_filter = "WHERE d.category = %(category)s" if category else ""
            sql = sql_trace_comment() + f"""
            WITH semantic AS (
                SELECT
                    c.chunk_id,
                    1.0 - (c.embedding <=> %(qvec)s) AS cosine_sim,
                    ROW_NUMBER() OVER (ORDER BY c.embedding <=> %(qvec)s) AS sem_rank
                FROM rag.policy_chunks c
                JOIN rag.policy_documents d ON d.doc_id = c.doc_id
                {category_filter}
                ORDER BY c.embedding <=> %(qvec)s
                LIMIT 20
            ),
            lexical AS (
                SELECT
                    c.chunk_id,
                    ts_rank_cd(c.search_tsv, websearch_to_tsquery('english', %(query)s)) AS lex_score,
                    ROW_NUMBER() OVER (
                        ORDER BY ts_rank_cd(c.search_tsv, websearch_to_tsquery('english', %(query)s)) DESC
                    ) AS lex_rank
                FROM rag.policy_chunks c
                JOIN rag.policy_documents d ON d.doc_id = c.doc_id
                WHERE c.search_tsv @@ websearch_to_tsquery('english', %(query)s)
                {"AND d.category = %(category)s" if category else ""}
                ORDER BY lex_score DESC
                LIMIT 20
            ),
            fused AS (
                SELECT
                    COALESCE(s.chunk_id, l.chunk_id) AS chunk_id,
                    COALESCE(s.cosine_sim, 0.0) AS cosine_sim,
                    COALESCE(l.lex_score, 0.0) AS lex_score,
                    COALESCE(1.0 / (%(rrf_k)s + s.sem_rank), 0.0)
                    + COALESCE(1.0 / (%(rrf_k)s + l.lex_rank), 0.0) AS rrf_score
                FROM semantic s
                FULL OUTER JOIN lexical l ON s.chunk_id = l.chunk_id
            )
            SELECT
                c.chunk_id,
                c.doc_id,
                d.title,
                d.category,
                c.section_code,
                c.section_heading,
                c.content,
                f.cosine_sim,
                f.lex_score,
                f.rrf_score
            FROM fused f
            JOIN rag.policy_chunks c ON c.chunk_id = f.chunk_id
            JOIN rag.policy_documents d ON d.doc_id = c.doc_id
            ORDER BY f.rrf_score DESC
            LIMIT %(top_k)s
            """
            params: dict[str, Any] = {
                "qvec": query_vec,
                "query": query,
                "rrf_k": rrf_k,
                "top_k": top_k,
            }
            if category:
                params["category"] = category

            try:
                async with self._pool.connection() as conn:
                    cur = await conn.execute(sql, params)
                    rows = await cur.fetchall()
            except Exception as exc:
                raise DatabaseError(
                    component=Component.RAG_PGVECTOR,
                    error_code="HYBRID_SEARCH_FAILED",
                    message=f"Hybrid pgvector search failed: {type(exc).__name__}",
                    retryable=True,
                    detail={"reason": str(exc)},
                ) from exc

            results = [
                RetrievedChunk(
                    chunk_id=r[0],
                    doc_id=r[1],
                    title=r[2],
                    category=r[3],
                    section_code=r[4],
                    section_heading=r[5],
                    content=r[6],
                    cosine_similarity=float(r[7]),
                    lexical_rank=float(r[8]),
                    rrf_score=float(r[9]),
                )
                for r in rows
            ]
            span.attributes["hits"] = len(results)
            if results:
                span.attributes["top_doc"] = f"{results[0].doc_id} {results[0].section_code}"
                span.attributes["top_cosine"] = round(results[0].cosine_similarity, 4)
            return results
