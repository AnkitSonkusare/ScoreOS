from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.secrets import SecretStore
from app.database.fts import build_fts_queries, extract_query_terms
from app.models.academic import Subject
from app.models.chat import AIProviderConfig
from app.models.document import Document, DocumentChunk
from app.rag.embeddings.client import EmbeddingError, embed_texts
from app.rag.embeddings.local_embedder import (
    DEFAULT_LOCAL_EMBEDDING_MODEL,
    embed_texts_local,
    get_default_fastembed_cache_dir,
    is_fastembed_model_cached,
)
from app.rag.vector_store import QdrantLocalAdapter
from app.schemas.rag import RetrievalInfo, RetrievedChunkOut

logger = logging.getLogger(__name__)


def _build_excerpt(content: str, max_len: int = 520) -> str:
    """Preserves Markdown newlines, tables, and display LaTeX instead of collapsing to one line."""
    cleaned = (content or "").replace("\r\n", "\n").strip()
    if len(cleaned) <= max_len:
        return cleaned
    cutoff = cleaned.rfind("\n\n", 0, max_len)
    if cutoff < max_len // 2:
        cutoff = cleaned.rfind("\n", 0, max_len)
    if cutoff < max_len // 2:
        cutoff = cleaned.rfind(" ", 0, max_len)
    if cutoff <= 0:
        cutoff = max_len
    snippet = cleaned[:cutoff].rstrip()
    # Keep unclosed display math or fenced code blocks balanced in preview popovers
    if len(snippet.split("```")) % 2 == 0:
        snippet += "\n```"
    if snippet.count("$$") % 2 == 1:
        snippet += " $$"
    return snippet + "…"


def _run_fts5_sql(
    db: Session,
    *,
    fts_query: str,
    limit: int,
    subject_id: str | None,
    unit_id: str | None,
    topic_id: str | None,
    category: str | None,
    file_ext: str | None,
    document_ids: list[str] | None = None,
    exclude_document_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    if not fts_query:
        return []
    where_clauses = ["document_chunks_fts MATCH :q"]
    params: dict[str, Any] = {"q": fts_query, "limit": limit}

    if subject_id:
        where_clauses.append("c.subject_id = :subject_id")
        params["subject_id"] = subject_id
    if unit_id:
        where_clauses.append("c.unit_id = :unit_id")
        params["unit_id"] = unit_id
    if topic_id:
        where_clauses.append("c.topic_id = :topic_id")
        params["topic_id"] = topic_id
    if category:
        where_clauses.append("d.category = :category")
        params["category"] = category
    if file_ext:
        where_clauses.append("d.file_ext = :file_ext")
        params["file_ext"] = file_ext.lower().lstrip(".")
    if document_ids:
        placeholders = []
        for idx, did in enumerate(document_ids):
            k = f"doc_in_{idx}"
            placeholders.append(f":{k}")
            params[k] = did
        where_clauses.append(f"c.document_id IN ({', '.join(placeholders)})")
    if exclude_document_ids:
        placeholders = []
        for idx, did in enumerate(exclude_document_ids):
            k = f"doc_ex_{idx}"
            placeholders.append(f":{k}")
            params[k] = did
        where_clauses.append(f"c.document_id NOT IN ({', '.join(placeholders)})")

    # Boost section_title (2.5x) and filename (1.5x) over raw body content (1.0x)
    sql = f"""
        SELECT
            c.id AS chunk_id,
            c.document_id,
            c.subject_id,
            c.unit_id,
            c.topic_id,
            c.page_number,
            c.section_title,
            c.chunk_type,
            c.content,
            d.original_filename AS filename,
            s.name AS subject_name,
            bm25(document_chunks_fts, 1.0, 2.5, 1.5) AS raw_bm25
        FROM document_chunks_fts
        JOIN document_chunks c ON c.id = document_chunks_fts.chunk_id
        JOIN documents d ON d.id = c.document_id
        LEFT JOIN subjects s ON s.id = c.subject_id
        WHERE {' AND '.join(where_clauses)}
        ORDER BY raw_bm25 ASC
        LIMIT :limit
    """
    try:
        rows = db.execute(text(sql), params).mappings().all()
    except Exception as exc:
        logger.warning("FTS5 query failed (%s): %s", fts_query, exc)
        return []

    results: list[dict[str, Any]] = []
    for row in rows:
        raw = float(row["raw_bm25"] or 0.0)
        # bm25() in SQLite FTS5 is negative (more negative = better match)
        kw_score = max(0.05, min(1.0, round(abs(raw) / (abs(raw) + 2.0), 4))) if raw != 0 else 0.5
        results.append(
            {
                "chunk_id": row["chunk_id"],
                "document_id": row["document_id"],
                "filename": row["filename"],
                "subject_id": row["subject_id"],
                "subject_name": row["subject_name"],
                "unit_id": row["unit_id"],
                "topic_id": row["topic_id"],
                "page_number": row["page_number"],
                "section_title": row["section_title"],
                "chunk_type": row["chunk_type"],
                "content": row["content"],
                "keyword_score": kw_score,
            }
        )
    return results


def search_fts5(
    db: Session,
    *,
    query: str,
    limit: int = 20,
    subject_id: str | None = None,
    unit_id: str | None = None,
    topic_id: str | None = None,
    category: str | None = None,
    file_ext: str | None = None,
    document_ids: list[str] | None = None,
    exclude_document_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Two-tier FTS5 search: runs strict AND first for precision, relaxes to OR if < 3 hits."""
    strict_q, relaxed_q = build_fts_queries(query)
    if not relaxed_q:
        return []

    strict_hits = (
        _run_fts5_sql(
            db,
            fts_query=strict_q,
            limit=limit,
            subject_id=subject_id,
            unit_id=unit_id,
            topic_id=topic_id,
            category=category,
            file_ext=file_ext,
            document_ids=document_ids,
            exclude_document_ids=exclude_document_ids,
        )
        if strict_q and strict_q != relaxed_q
        else []
    )
    if len(strict_hits) >= 3:
        for h in strict_hits:
            h["strict_match"] = True
        return strict_hits

    seen_ids = {h["chunk_id"] for h in strict_hits}
    for h in strict_hits:
        h["strict_match"] = True
    relaxed_hits = _run_fts5_sql(
        db,
        fts_query=relaxed_q,
        limit=limit,
        subject_id=subject_id,
        unit_id=unit_id,
        topic_id=topic_id,
        category=category,
        file_ext=file_ext,
        document_ids=document_ids,
        exclude_document_ids=exclude_document_ids,
    )
    for h in relaxed_hits:
        if h["chunk_id"] not in seen_ids:
            h["strict_match"] = False
            strict_hits.append(h)
            if len(strict_hits) >= limit:
                break
    return strict_hits


def _compute_rerank_boost(
    item: dict[str, Any],
    query_terms: list[str],
    raw_query: str,
    boost_terms: list[str] | None = None,
) -> float:
    """Lightweight CPU reranker signal combining term coverage, phrase hit, and heading match."""
    content_low = (item.get("content") or "").lower()
    section_low = (item.get("section_title") or "").lower()
    raw_low = raw_query.strip().lower()
    boost = 0.0

    if query_terms:
        matched_terms = sum(1 for t in query_terms if t.lower() in content_low or t.lower() in section_low)
        coverage = matched_terms / len(query_terms)
        heading_hits = sum(1 for t in query_terms if t.lower() in section_low)
        heading_boost = min(0.012, heading_hits * 0.004)
        phrase_boost = 0.01 if len(raw_low) >= 6 and raw_low in content_low else 0.0
        strict_boost = 0.008 if item.get("strict_match") else 0.0
        boost += coverage * 0.016 + heading_boost + phrase_boost + strict_boost

    if boost_terms:
        b_hits = sum(1 for t in boost_terms if t.lower() in content_low or t.lower() in section_low)
        boost += min(0.010, (b_hits / len(boost_terms)) * 0.010)
    return boost


# Subject-agnostic quantitative / worked-problem cues (no domain-specific units or symbols)
_QUANT_CUE_TOKENS = (
    "$$", "\\frac", "\\sqrt", "\\sum", "\\int", "\\prod",
    "=", "%", "example", "given", "calculate", "compute", "solve",
    "find ", "solution", "numerical", "problem", "formula", "expression", "step ",
)
_NUMERIC_UNIT_RE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:[a-zA-Z%°/]{1,8})\b")


def fetch_scoped_study_chunks(
    db: Session,
    *,
    intent: str,
    top_k: int = 6,
    subject_id: str | None = None,
    unit_id: str | None = None,
    topic_id: str | None = None,
    topic_title: str | None = None,
    after_pages_by_doc: dict[str, int] | None = None,
) -> list[RetrievedChunkOut]:
    """Zero-cost intelligent chunk selector for broad/starter/intent queries within a real scope.

    Handles ``start_overview``, ``continue_next``, ``numerical``, ``formulas``,
    ``derivation``, and ``exam_important`` without ever returning 0 excerpts when notes exist.
    """
    q = (
        db.query(DocumentChunk, Document.original_filename, Subject.name, Document.category)
        .join(Document, Document.id == DocumentChunk.document_id)
        .outerjoin(Subject, Subject.id == DocumentChunk.subject_id)
    )
    if topic_id and db.query(DocumentChunk.id).filter(DocumentChunk.topic_id == topic_id).first():
        q = q.filter(DocumentChunk.topic_id == topic_id)
    elif unit_id and db.query(DocumentChunk.id).filter(DocumentChunk.unit_id == unit_id).first():
        q = q.filter(DocumentChunk.unit_id == unit_id)
    elif subject_id:
        q = q.filter(DocumentChunk.subject_id == subject_id)

    rows = q.order_by(DocumentChunk.page_number, DocumentChunk.chunk_index).all()
    if not rows:
        return []

    # Prefer rich study notes over syllabus-only files when study chunks exist
    non_syllabus = [r for r in rows if (r[3] or "").lower() != "syllabus"]
    pool = non_syllabus if non_syllabus else rows

    topic_terms = [t.lower() for t in extract_query_terms(topic_title or "")] if topic_title else []

    def _base_score(ch: DocumentChunk) -> float:
        text_low = (ch.content or "").lower()
        sec_low = (ch.section_title or "").lower()
        sc = 0.0
        # Prefer substantial chunks over tiny headers
        sc += min(1.0, len(text_low) / 900.0) * 0.4
        if topic_terms:
            hits = sum(1 for t in topic_terms if t in text_low or t in sec_low)
            sc += (hits / len(topic_terms)) * 1.2
        if intent == "numerical":
            sc += sum(0.35 for tok in _QUANT_CUE_TOKENS if tok.lower() in text_low)
            num_unit_hits = len(_NUMERIC_UNIT_RE.findall(ch.content or ""))
            sc += min(1.5, num_unit_hits * 0.25)
            if any(k in text_low for k in ("example", "calculate", "compute", "solve", "find ", "given:", "sol.", "numerical")):
                sc += 1.4
            if "$$" in (ch.content or "") or "\\frac" in (ch.content or ""):
                sc += 0.9
        elif intent in ("formulas", "derivation"):
            if any(k in text_low for k in ("$$", "\\frac", "\\sqrt", "\\int", "\\partial", "expression", "derive", "proof", "theorem", "principle")):
                sc += 1.8
            sc += (ch.content or "").count("=") * 0.05
        elif intent == "exam_important":
            if any(k in text_low for k in ("important", "remember", "definition", "law", "principle", "experiment", "difference", "property", "$$")):
                sc += 1.2
        return sc

    selected_rows: list[tuple[DocumentChunk, str, str | None, str | None]] = []
    if intent == "continue_next" and after_pages_by_doc:
        # Advance sequentially past the last cited page(s) in the conversation
        after = [
            r for r in pool
            if (r[0].page_number or 0) > after_pages_by_doc.get(r[0].document_id, 0)
        ]
        selected_rows = (after if after else pool)[:top_k]
    elif intent in ("numerical", "formulas", "derivation", "exam_important"):
        ranked = sorted(pool, key=lambda r: _base_score(r[0]), reverse=True)
        selected_rows = ranked[:top_k]
    else:
        # Balanced overview/start sampling from early -> middle -> key sections
        if len(pool) <= top_k:
            selected_rows = pool
        elif topic_terms:
            ranked = sorted(pool, key=lambda r: _base_score(r[0]), reverse=True)
            selected_rows = sorted(ranked[:top_k], key=lambda r: (r[0].page_number or 0, r[0].chunk_index))
        else:
            step = max(1, len(pool) // top_k)
            picked = [pool[i] for i in range(0, len(pool), step)][:top_k]
            selected_rows = picked

    return [
        RetrievedChunkOut(
            chunk_id=ch.id,
            document_id=ch.document_id,
            filename=fname,
            subject_id=ch.subject_id,
            subject_name=sname,
            unit_id=ch.unit_id,
            topic_id=ch.topic_id,
            page_number=ch.page_number,
            section_title=ch.section_title,
            chunk_type=ch.chunk_type,
            content=ch.content,
            excerpt=_build_excerpt(ch.content),
            score=round(max(0.55, 0.92 - idx * 0.04), 4),
            source_type="keyword",
        )
        for idx, (ch, fname, sname, _cat) in enumerate(selected_rows)
    ]


async def hybrid_retrieve(
    db: Session,
    *,
    vector_store: QdrantLocalAdapter,
    secret_store: SecretStore,
    query: str,
    mode: str = "hybrid",
    top_k: int = 8,
    subject_id: str | None = None,
    unit_id: str | None = None,
    topic_id: str | None = None,
    category: str | None = None,
    file_ext: str | None = None,
    document_ids: list[str] | None = None,
    exclude_document_ids: list[str] | None = None,
    fastembed_cache_dir: Path | None = None,
    min_relevance_score: float = 0.25,
    boost_terms: list[str] | None = None,
    fts_extra_query: str | None = None,
) -> tuple[list[RetrievedChunkOut], RetrievalInfo]:
    """Combines two-tier SQLite FTS5 BM25 + Qdrant Local dense search via RRF + CPU reranking.

    Automatically uses the cached local FastEmbed model (``intfloat/multilingual-e5-small``)
    when no remote embedding provider is configured so embedded Qdrant chunks are always active.
    """
    candidate_k = max(top_k * 4, 24)
    query_terms = extract_query_terms(query)
    cache_dir = fastembed_cache_dir or get_default_fastembed_cache_dir()

    keyword_hits: list[dict[str, Any]] = []
    if mode in ("hybrid", "keyword"):
        fts_q = f"{query} {fts_extra_query}".strip() if fts_extra_query else query
        keyword_hits = search_fts5(
            db,
            query=fts_q,
            limit=candidate_k,
            subject_id=subject_id,
            unit_id=unit_id,
            topic_id=topic_id,
            category=category,
            file_ext=file_ext,
            document_ids=document_ids,
            exclude_document_ids=exclude_document_ids,
        )

    semantic_available = False
    semantic_reason: str | None = None
    emb_model_used: str | None = None
    vector_hits: list[dict[str, Any]] = []

    if mode in ("hybrid", "semantic"):
        emb_provider = (
            db.query(AIProviderConfig)
            .filter(
                AIProviderConfig.is_default_embedding.is_(True),
                AIProviderConfig.is_enabled.is_(True),
                AIProviderConfig.embedding_model.isnot(None),
            )
            .first()
        )
        local_e5_ready = (
            is_fastembed_model_cached(cache_dir)
            and db.query(DocumentChunk)
            .filter(
                DocumentChunk.is_embedded.is_(True),
                DocumentChunk.embedding_model == DEFAULT_LOCAL_EMBEDDING_MODEL,
            )
            .count()
            > 0
        )
        if not vector_store.is_available:
            semantic_reason = f"Local vector store unavailable: {vector_store.status}"
        elif (emb_provider is None or not emb_provider.embedding_model) and local_e5_ready:
            # Automatically activate cached local FastEmbed vectors so Qdrant is never left idle!
            try:
                emb = await asyncio.to_thread(
                    embed_texts_local,
                    [query],
                    model=DEFAULT_LOCAL_EMBEDDING_MODEL,
                    cache_dir=cache_dir,
                    input_type="query",
                )
                if emb.vectors:
                    vector_hits = vector_store.search(
                        query_vector=emb.vectors[0],
                        limit=candidate_k,
                        subject_id=subject_id,
                        unit_id=unit_id,
                        topic_id=topic_id,
                        category=category,
                        file_ext=file_ext,
                        embedding_model=emb.model,
                        document_ids=document_ids,
                        exclude_document_ids=exclude_document_ids,
                    )
                    if not vector_hits:
                        vector_hits = vector_store.search(
                            query_vector=emb.vectors[0],
                            limit=candidate_k,
                            subject_id=subject_id,
                            unit_id=unit_id,
                            topic_id=topic_id,
                            category=category,
                            file_ext=file_ext,
                            embedding_model=None,
                            document_ids=document_ids,
                            exclude_document_ids=exclude_document_ids,
                        )
                    emb_model_used = emb.model
                    semantic_available = True
            except Exception as exc:
                semantic_reason = f"Local vector search error: {exc}"
                logger.warning("Local FastEmbed query fallback error: %s", exc)
        elif emb_provider is None or not emb_provider.embedding_model:
            semantic_reason = (
                "No embedding model is configured. Add an OpenAI-compatible provider with an "
                "embedding model (or download Local Offline Embeddings) in Settings → AI Providers."
            )
        else:
            embedded_count = db.query(DocumentChunk).filter(DocumentChunk.is_embedded.is_(True)).count()
            if embedded_count == 0:
                semantic_reason = (
                    "Embedding model is configured, but no document chunks are embedded yet. "
                    "Run Storage → Embed Chunks to generate local embeddings."
                )
            else:
                try:
                    if emb_provider.provider_type == "local_fastembed":
                        emb = await asyncio.to_thread(
                            embed_texts_local,
                            [query],
                            model=emb_provider.embedding_model or DEFAULT_LOCAL_EMBEDDING_MODEL,
                            cache_dir=cache_dir,
                            input_type="query",
                        )
                    else:
                        api_key = secret_store.decrypt(emb_provider.encrypted_api_key)
                        emb = await embed_texts(
                            base_url=emb_provider.base_url,
                            api_key=api_key,
                            model=emb_provider.embedding_model,
                            texts=[query],
                            timeout_seconds=min(emb_provider.timeout_seconds, 30),
                        )
                    if emb.vectors:
                        vector_hits = vector_store.search(
                            query_vector=emb.vectors[0],
                            limit=candidate_k,
                            subject_id=subject_id,
                            unit_id=unit_id,
                            topic_id=topic_id,
                            category=category,
                            file_ext=file_ext,
                            embedding_model=emb.model,
                            document_ids=document_ids,
                            exclude_document_ids=exclude_document_ids,
                        )
                        # Fallback without exact model-string filter if model alias differs in same dim collection
                        if not vector_hits:
                            vector_hits = vector_store.search(
                                query_vector=emb.vectors[0],
                                limit=candidate_k,
                                subject_id=subject_id,
                                unit_id=unit_id,
                                topic_id=topic_id,
                                category=category,
                                file_ext=file_ext,
                                embedding_model=None,
                                document_ids=document_ids,
                                exclude_document_ids=exclude_document_ids,
                            )
                        emb_model_used = emb.model
                        semantic_available = True
                except EmbeddingError as exc:
                    # 1. Try user-configured fallback embedding provider first
                    import json as _json
                    from app.models.system import AppSetting

                    fb_emb_p: AIProviderConfig | None = None
                    fb_row = db.query(AppSetting).filter(AppSetting.key == "provider_fallbacks").first()
                    if fb_row:
                        try:
                            fb_id = (_json.loads(fb_row.value_json) or {}).get("embedding_provider_id")
                            if fb_id and fb_id != emb_provider.id:
                                fb_emb_p = (
                                    db.query(AIProviderConfig)
                                    .filter(
                                        AIProviderConfig.id == fb_id,
                                        AIProviderConfig.is_enabled.is_(True),
                                        AIProviderConfig.embedding_model.isnot(None),
                                    )
                                    .first()
                                )
                        except Exception:
                            fb_emb_p = None
                    if fb_emb_p is not None and fb_emb_p.embedding_model:
                        try:
                            if fb_emb_p.provider_type == "local_fastembed":
                                emb = await asyncio.to_thread(
                                    embed_texts_local,
                                    [query],
                                    model=fb_emb_p.embedding_model or DEFAULT_LOCAL_EMBEDDING_MODEL,
                                    cache_dir=cache_dir,
                                    input_type="query",
                                )
                            else:
                                fb_key = secret_store.decrypt(fb_emb_p.encrypted_api_key)
                                emb = await embed_texts(
                                    base_url=fb_emb_p.base_url,
                                    api_key=fb_key,
                                    model=fb_emb_p.embedding_model,
                                    texts=[query],
                                    timeout_seconds=min(fb_emb_p.timeout_seconds, 30),
                                )
                            if emb.vectors:
                                vector_hits = vector_store.search(
                                    query_vector=emb.vectors[0],
                                    limit=candidate_k,
                                    subject_id=subject_id,
                                    unit_id=unit_id,
                                    topic_id=topic_id,
                                    category=category,
                                    file_ext=file_ext,
                                    embedding_model=None,
                                    document_ids=document_ids,
                                    exclude_document_ids=exclude_document_ids,
                                )
                                emb_model_used = emb.model
                                semantic_available = True
                                semantic_reason = (
                                    f"Primary embeddings failed ({exc}); used fallback '{fb_emb_p.name} · {fb_emb_p.embedding_model}'."
                                )
                        except Exception as fb_exc:
                            logger.warning("Fallback embedding provider failed: %s", fb_exc)

                    if (
                        not semantic_available
                        and emb_provider.provider_type != "local_fastembed"
                        and is_fastembed_model_cached(cache_dir)
                        and db.query(DocumentChunk)
                        .filter(
                            DocumentChunk.is_embedded.is_(True),
                            DocumentChunk.embedding_model == DEFAULT_LOCAL_EMBEDDING_MODEL,
                        )
                        .count()
                        > 0
                    ):
                        emb = await asyncio.to_thread(
                            embed_texts_local,
                            [query],
                            model=DEFAULT_LOCAL_EMBEDDING_MODEL,
                            cache_dir=cache_dir,
                            input_type="query",
                        )
                        if emb.vectors:
                            vector_hits = vector_store.search(
                                query_vector=emb.vectors[0],
                                limit=candidate_k,
                                subject_id=subject_id,
                                unit_id=unit_id,
                                topic_id=topic_id,
                                category=category,
                                file_ext=file_ext,
                                embedding_model=None,
                                document_ids=document_ids,
                                exclude_document_ids=exclude_document_ids,
                            )
                            emb_model_used = emb.model
                            semantic_available = True
                            semantic_reason = (
                                f"Remote embeddings failed ({exc}); used cached local '{DEFAULT_LOCAL_EMBEDDING_MODEL}'."
                            )
                    elif not semantic_available:
                        semantic_reason = str(exc)
                        logger.warning("Semantic retrieval unavailable, falling back to FTS5: %s", exc)
                except Exception as exc:
                    semantic_reason = f"Semantic search error: {exc}"
                    logger.warning("Unexpected semantic search error: %s", exc)

    # Reciprocal Rank Fusion (k=60) + lightweight CPU rerank boost
    rrf_k = 60.0
    merged: dict[str, dict[str, Any]] = {}

    for rank, item in enumerate(keyword_hits, start=1):
        cid = item["chunk_id"]
        merged[cid] = {
            **item,
            "rrf_score": 1.0 / (rrf_k + rank),
            "vector_score": None,
            "has_kw": True,
            "has_vec": False,
        }

    # Resolve DB metadata for any vector hits not already in keyword hits
    missing_ids = [h["chunk_id"] for h in vector_hits if h["chunk_id"] not in merged]
    hydrated_chunks: dict[str, dict[str, Any]] = {}
    if missing_ids:
        rows = (
            db.query(DocumentChunk, Document.original_filename, Subject.name)
            .join(Document, Document.id == DocumentChunk.document_id)
            .outerjoin(Subject, Subject.id == DocumentChunk.subject_id)
            .filter(DocumentChunk.id.in_(missing_ids))
            .all()
        )
        for chunk, fname, sname in rows:
            hydrated_chunks[chunk.id] = {
                "chunk_id": chunk.id,
                "document_id": chunk.document_id,
                "filename": fname,
                "subject_id": chunk.subject_id,
                "subject_name": sname,
                "unit_id": chunk.unit_id,
                "topic_id": chunk.topic_id,
                "page_number": chunk.page_number,
                "section_title": chunk.section_title,
                "chunk_type": chunk.chunk_type,
                "content": chunk.content,
            }

    for rank, hit in enumerate(vector_hits, start=1):
        cid = hit["chunk_id"]
        vec_score = round(float(hit["score"]), 4)
        rrf_contrib = 1.2 / (rrf_k + rank)
        if cid in merged:
            merged[cid]["rrf_score"] += rrf_contrib
            merged[cid]["vector_score"] = vec_score
            merged[cid]["has_vec"] = True
        elif cid in hydrated_chunks:
            merged[cid] = {
                **hydrated_chunks[cid],
                "rrf_score": rrf_contrib,
                "keyword_score": None,
                "vector_score": vec_score,
                "has_kw": False,
                "has_vec": True,
            }

    for item in merged.values():
        item["rrf_score"] += _compute_rerank_boost(item, query_terms, query, boost_terms=boost_terms)

    ranked = sorted(merged.values(), key=lambda x: x["rrf_score"], reverse=True)[:top_k]
    max_rrf = max((item["rrf_score"] for item in ranked), default=1.0) or 1.0
    best_vec = max((item["vector_score"] for item in ranked if item.get("vector_score") is not None), default=None)

    # Calibrated relevance check: flag low confidence when there are no keyword hits AND best cosine is weak
    # (or no results at all). Avoids forcing irrelevant chunks into the LLM prompt on unrelated questions.
    has_term_overlap = any(
        any(t.lower() in (it.get("content") or "").lower() or t.lower() in (it.get("section_title") or "").lower() for t in query_terms)
        for it in ranked[:3]
    ) if query_terms and ranked else False
    # Model-family calibration: E5-small cosine similarities are anisotropic (unrelated text
    # clusters around ~0.78–0.82 while true topical hits sit ≥ 0.84 or match FTS5 keywords).
    effective_min_score = min_relevance_score
    if semantic_available and emb_model_used and "e5" in emb_model_used.lower():
        effective_min_score = max(min_relevance_score, 0.84)

    low_confidence = False
    if not ranked:
        low_confidence = True
    elif not keyword_hits and best_vec is not None and best_vec < effective_min_score and not has_term_overlap:
        low_confidence = True
    elif not semantic_available and not has_term_overlap:
        low_confidence = True

    results: list[RetrievedChunkOut] = []
    for item in ranked:
        if item["has_kw"] and item["has_vec"]:
            source_type = "hybrid"
        elif item["has_vec"]:
            source_type = "vector"
        else:
            source_type = "keyword"
        results.append(
            RetrievedChunkOut(
                chunk_id=item["chunk_id"],
                document_id=item["document_id"],
                filename=item["filename"],
                subject_id=item["subject_id"],
                subject_name=item["subject_name"],
                unit_id=item["unit_id"],
                topic_id=item["topic_id"],
                page_number=item["page_number"],
                section_title=item["section_title"],
                chunk_type=item["chunk_type"],
                content=item["content"],
                excerpt=_build_excerpt(item["content"]),
                score=round(item["rrf_score"] / max_rrf, 4),
                keyword_score=item.get("keyword_score"),
                vector_score=item.get("vector_score"),
                source_type=source_type,
            )
        )

    if mode == "keyword":
        mode_used = "fts5_only" if results else "none"
    elif mode == "semantic":
        mode_used = "vector_only" if semantic_available else "none"
    else:
        if semantic_available and keyword_hits:
            mode_used = "hybrid"
        elif semantic_available and vector_hits:
            mode_used = "vector_only"
        elif keyword_hits:
            mode_used = "fts5_only"
        else:
            mode_used = "none"

    info = RetrievalInfo(
        mode_used=mode_used,
        semantic_available=semantic_available,
        semantic_reason=semantic_reason,
        total_candidates=len(merged),
        returned_count=len(results),
        best_vector_score=best_vec,
        low_confidence=low_confidence,
    )
    return results, info
