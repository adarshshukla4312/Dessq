"""Section-aware Markdown policy chunker preserving document and section citations."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PolicyDocument:
    doc_id: str
    slug: str
    title: str
    category: str
    version: str
    effective_date: str
    owner: str
    content_sha256: str
    body: str


@dataclass(frozen=True)
class PolicyChunk:
    chunk_id: str
    doc_id: str
    title: str
    category: str
    section_code: str
    section_heading: str
    chunk_index: int
    content: str
    token_count: int


def _parse_frontmatter(raw: str, path: Path) -> tuple[dict[str, str], str]:
    """Parse minimal key: value YAML-style frontmatter without external regex hacks."""
    lines = raw.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, raw
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}, raw

    meta: dict[str, str] = {}
    for line in lines[1:end_idx]:
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        meta[k.strip()] = v.strip()
    body = "\n".join(lines[end_idx + 1 :]).strip()
    return meta, body


def load_policy_document(path: Path) -> PolicyDocument:
    """Load a Markdown policy document and compute its content hash."""
    raw = path.read_text(encoding="utf-8")
    content_sha256 = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    meta, body = _parse_frontmatter(raw, path)
    doc_id = meta.get("doc_id") or path.stem.split("_", 1)[0]
    category = meta.get("category") or ("HR" if doc_id.startswith("HR") else "IT")
    return PolicyDocument(
        doc_id=doc_id,
        slug=path.stem,
        title=meta.get("title", path.stem.replace("_", " ")),
        category=category,
        version=meta.get("version", "1.0"),
        effective_date=meta.get("effective_date", "2026-01-01"),
        owner=meta.get("owner", "Operations"),
        content_sha256=content_sha256,
        body=body,
    )


def _extract_section_code_and_heading(heading_line: str) -> tuple[str, str]:
    """Extract section code (e.g. '§2.2') and clean heading title from a '## ...' line."""
    clean = heading_line.lstrip("#").strip()
    if clean.startswith("§"):
        parts = clean.split(None, 1)
        if len(parts) == 2:
            return parts[0], parts[1].strip()
        return parts[0], clean
    return "§0", clean


def _estimate_tokens(text: str) -> int:
    # Approximation suitable for chunk sizing metadata
    return max(1, len(text.split()) * 4 // 3)


def chunk_policy_document(doc: PolicyDocument, *, max_words: int = 320) -> list[PolicyChunk]:
    """Split a policy document along '## ' section boundaries with heading context."""
    sections: list[tuple[str, str, list[str]]] = []
    current_code = "§0"
    current_heading = doc.title
    buffer: list[str] = []

    for line in doc.body.splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            if buffer:
                text = "\n".join(buffer).strip()
                if text:
                    sections.append((current_code, current_heading, [text]))
                buffer = []
            current_code, current_heading = _extract_section_code_and_heading(stripped)
        elif stripped.startswith("# ") and not buffer:
            continue
        else:
            buffer.append(line)

    if buffer:
        text = "\n".join(buffer).strip()
        if text:
            sections.append((current_code, current_heading, [text]))

    chunks: list[PolicyChunk] = []
    chunk_index = 0
    for code, heading, texts in sections:
        full_text = "\n\n".join(texts).strip()
        paragraphs = [p.strip() for p in full_text.split("\n\n") if p.strip()]
        sub_buf: list[str] = []
        sub_words = 0

        for para in paragraphs:
            p_words = len(para.split())
            if sub_buf and (sub_words + p_words > max_words):
                body_text = "\n\n".join(sub_buf)
                contextual = f"[{doc.doc_id} {code}] {doc.title} — {heading}\n\n{body_text}"
                chunks.append(
                    PolicyChunk(
                        chunk_id=f"{doc.doc_id}-{chunk_index:03d}",
                        doc_id=doc.doc_id,
                        title=doc.title,
                        category=doc.category,
                        section_code=code,
                        section_heading=heading,
                        chunk_index=chunk_index,
                        content=contextual,
                        token_count=_estimate_tokens(contextual),
                    )
                )
                chunk_index += 1
                sub_buf = []
                sub_words = 0
            sub_buf.append(para)
            sub_words += p_words

        if sub_buf:
            body_text = "\n\n".join(sub_buf)
            contextual = f"[{doc.doc_id} {code}] {doc.title} — {heading}\n\n{body_text}"
            chunks.append(
                PolicyChunk(
                    chunk_id=f"{doc.doc_id}-{chunk_index:03d}",
                    doc_id=doc.doc_id,
                    title=doc.title,
                    category=doc.category,
                    section_code=code,
                    section_heading=heading,
                    chunk_index=chunk_index,
                    content=contextual,
                    token_count=_estimate_tokens(contextual),
                )
            )
            chunk_index += 1

    return chunks
