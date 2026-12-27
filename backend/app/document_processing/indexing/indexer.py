from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.secrets import SecretStore
from app.database.fts import delete_document_fts, ensure_fts_table, insert_chunk_fts_rows
from app.document_processing.chunking.sanitizer import count_clean_words, is_meaningful_chunk
from app.document_processing.chunking.semantic_chunker import ChunkDraft
from app.document_processing.parsers.base import ParsedDocument
from app.models.academic import Subject
from app.models.chat import AIProviderConfig
from app.models.document import Document, DocumentAsset, DocumentChunk, DocumentPage
from app.rag.embeddings.client import EmbeddingError, embed_texts
from app.rag.embeddings.local_embedder import (
    DEFAULT_LOCAL_EMBEDDING_MODEL,
    embed_texts_local,
    get_default_fastembed_cache_dir,
    is_fastembed_model_cached,
)
from app.rag.vector_store import QdrantLocalAdapter

logger = logging.getLogger(__name__)


def _build_contextual_embed_text(
    doc: Document, chunk: DocumentChunk, subject_name: str | None
) -> str:
    """Prepends lightweight document/section context strictly for embedding quality ($0 Contextual Retrieval)."""
    header_parts = [f"File: {doc.original_filename}"]
    if subject_name:
        header_parts.append(f"Subject: {subject_name}")
    if chunk.section_title:
        header_parts.append(f"Section: {chunk.section_title}")
    if chunk.page_number:
        header_parts.append(f"Page: {chunk.page_number}")
    return f"[{' | '.join(header_parts)}]\n{chunk.content}"


def replace_extracted_content(
    db: Session,
    doc: Document,
    parsed: ParsedDocument,
    chunks: list[ChunkDraft],
    *,
    vector_store: QdrantLocalAdapter,
) -> list[DocumentChunk]:
    """Atomically replaces pages, assets, chunks, FTS5 entries, and stale vectors."""
    ensure_fts_table(db)

    # Clear prior vector points & FTS5 entries to strictly avoid duplicate indexing
    vector_store.delete_document_points(doc.id)
    delete_document_fts(db, doc.id)

    db.query(DocumentPage).filter(DocumentPage.document_id == doc.id).delete()
    db.query(DocumentAsset).filter(DocumentAsset.document_id == doc.id).delete()
    db.query(DocumentChunk).filter(DocumentChunk.document_id == doc.id).delete()
    db.flush()

    for p in parsed.pages:
        db.add(
            DocumentPage(
                document_id=doc.id,
                page_number=p.page_number,
                text_content=p.text_content,
                tables_json=json.dumps(p.tables),
                preview_path=p.preview_relative_path,
                extraction_method=p.extraction_method,
                ocr_confidence=p.ocr_confidence,
                has_images=p.has_images,
                has_tables=p.has_tables,
                duration_ms=p.duration_ms,
                error_message=p.error_message,
            )
        )

    for a in parsed.assets:
        db.add(
            DocumentAsset(
                document_id=doc.id,
                page_number=a.page_number,
                asset_type=a.asset_type,
                file_path=a.relative_path,
                mime_type=a.mime_type,
                width=a.width,
                height=a.height,
                caption=a.caption,
            )
        )

    created_chunks: list[DocumentChunk] = []
    for ch in chunks:
        orm_chunk = DocumentChunk(
            document_id=doc.id,
            subject_id=doc.subject_id,
            unit_id=doc.unit_id,
            topic_id=doc.topic_id,
            page_number=ch.page_number,
            chunk_index=ch.chunk_index,
            section_title=ch.section_title,
            chunk_type=ch.chunk_type,
            content=ch.content,
            token_estimate=ch.token_estimate,
            is_embedded=False,
            embedding_model=None,
        )
        db.add(orm_chunk)
        created_chunks.append(orm_chunk)

    db.flush()

    fts_rows = [
        {
            "chunk_id": ch.id,
            "document_id": doc.id,
            "subject_id": doc.subject_id or "",
            "content": ch.content,
            "section_title": ch.section_title or "",
            "filename": doc.original_filename,
        }
        for ch in created_chunks
    ]
    insert_chunk_fts_rows(db, fts_rows)

    doc.page_count = parsed.page_count
    doc.word_count = sum(count_clean_words(p.text_content or "") for p in parsed.pages)
    doc.chunk_count = len(created_chunks)
    doc.asset_count = len(parsed.assets)
    doc.ocr_used = parsed.ocr_used
    doc.ocr_engine = parsed.ocr_engine
    doc.warnings_json = json.dumps(parsed.warnings)
    doc.metadata_json = json.dumps(parsed.metadata)
    doc.processed_at = datetime.now(timezone.utc)
    db.commit()
    return created_chunks


async def embed_document_chunks(
    db: Session,
    doc: Document,
    *,
    vector_store: QdrantLocalAdapter,
    secret_store: SecretStore,
    fastembed_cache_dir: Path | None = None,
    allow_local_fallback: bool = True,
) -> tuple[str, str | None]:
    """Generates embeddings for clean, meaningful chunks if an embedding provider is configured.

    Never fabricates embeddings: returns ``skipped_no_provider`` clearly if unconfigured.
    """
    raw_chunks = (
        db.query(DocumentChunk)
        .filter(DocumentChunk.document_id == doc.id)
        .order_by(DocumentChunk.chunk_index)
        .all()
    )
    chunks = [c for c in raw_chunks if is_meaningful_chunk(c.content, min_chars=12)]
    skipped_junk = len(raw_chunks) - len(chunks)
    if skipped_junk > 0:
        logger.info("Embedding hygiene skipped %d low-signal/empty chunk(s) for doc %s", skipped_junk, doc.id)
    if not chunks:
        doc.embedding_status = "skipped_no_provider"
        db.commit()
        return "skipped_no_provider", None

    emb_provider = (
        db.query(AIProviderConfig)
        .filter(
            AIProviderConfig.is_default_embedding.is_(True),
            AIProviderConfig.is_enabled.is_(True),
            AIProviderConfig.embedding_model.isnot(None),
        )
        .first()
    )
    fallback_note: str | None = None
    cache_dir = fastembed_cache_dir or get_default_fastembed_cache_dir()
    subject_name = (
        db.query(Subject.name).filter(Subject.id == doc.subject_id).scalar()
        if doc.subject_id
        else None
    )
    texts_to_embed = [_build_contextual_embed_text(doc, c, subject_name) for c in chunks]
    if emb_provider is None or not emb_provider.embedding_model:
        if allow_local_fallback and is_fastembed_model_cached(cache_dir):
            import asyncio

            emb = await asyncio.to_thread(
                embed_texts_local,
                texts_to_embed,
                model=DEFAULT_LOCAL_EMBEDDING_MODEL,
                cache_dir=cache_dir,
                input_type="passage",
            )
            fallback_note = (
                f"No remote embedding provider active — used cached local '{DEFAULT_LOCAL_EMBEDDING_MODEL}' fallback."
            )
        else:
            doc.embedding_status = "skipped_no_provider"
            db.commit()
            return (
                "skipped_no_provider",
                "Keyword search (FTS5) is active. Configure an embedding provider in Settings → AI Providers (or add Local Offline Embeddings) to enable semantic vector search.",
            )
    else:
        if not vector_store.is_available:
            vector_store.initialize()
        if not vector_store.is_available:
            doc.embedding_status = "failed"
            db.commit()
            return "failed", f"Vector store unavailable: {vector_store.status}"

        try:
            if emb_provider.provider_type == "local_fastembed":
                import asyncio

                emb = await asyncio.to_thread(
                    embed_texts_local,
                    texts_to_embed,
                    model=emb_provider.embedding_model or DEFAULT_LOCAL_EMBEDDING_MODEL,
                    cache_dir=cache_dir,
                    input_type="passage",
                )
            else:
                api_key = secret_store.decrypt(emb_provider.encrypted_api_key)
                emb = await embed_texts(
                    base_url=emb_provider.base_url,
                    api_key=api_key,
                    model=emb_provider.embedding_model,
                    texts=texts_to_embed,
                    timeout_seconds=emb_provider.timeout_seconds,
                    batch_size=32,
                )
        except EmbeddingError as exc:
            logger.warning("Embedding failed for doc %s: %s", doc.id, exc)
            # 1. Try user-configured Embeddings fallback provider first
            from app.models.system import AppSetting

            emb = None
            fb_row = db.query(AppSetting).filter(AppSetting.key == "provider_fallbacks").first()
            if fb_row:
                try:
                    fb_id = (json.loads(fb_row.value_json) or {}).get("embedding_provider_id")
                    if fb_id and fb_id != emb_provider.id:
                        fb_p = (
                            db.query(AIProviderConfig)
                            .filter(
                                AIProviderConfig.id == fb_id,
                                AIProviderConfig.is_enabled.is_(True),
                                AIProviderConfig.embedding_model.isnot(None),
                            )
                            .first()
                        )
                        if fb_p and fb_p.embedding_model:
                            if fb_p.provider_type == "local_fastembed":
                                import asyncio

                                emb = await asyncio.to_thread(
                                    embed_texts_local,
                                    texts_to_embed,
                                    model=fb_p.embedding_model or DEFAULT_LOCAL_EMBEDDING_MODEL,
                                    cache_dir=cache_dir,
                                    input_type="passage",
                                )
                            else:
                                fb_key = secret_store.decrypt(fb_p.encrypted_api_key)
                                emb = await embed_texts(
                                    base_url=fb_p.base_url,
                                    api_key=fb_key,
                                    model=fb_p.embedding_model,
                                    texts=texts_to_embed,
                                    timeout_seconds=fb_p.timeout_seconds,
                                    batch_size=32,
                                )
                            fallback_note = (
                                f"Primary embeddings failed ({exc}); used fallback '{fb_p.name} · {fb_p.embedding_model}'."
                            )
                except Exception as fb_exc:
                    logger.warning("Fallback embedding failed for doc %s: %s", doc.id, fb_exc)
                    emb = None

            if (
                emb is None
                and allow_local_fallback
                and emb_provider.provider_type != "local_fastembed"
                and is_fastembed_model_cached(cache_dir)
            ):
                import asyncio

                emb = await asyncio.to_thread(
                    embed_texts_local,
                    texts_to_embed,
                    model=DEFAULT_LOCAL_EMBEDDING_MODEL,
                    cache_dir=cache_dir,
                    input_type="passage",
                )
                fallback_note = (
                    f"Remote embeddings failed ({exc}); fell back to local '{DEFAULT_LOCAL_EMBEDDING_MODEL}'."
                )
            elif emb is None:
                doc.embedding_status = "failed"
                db.commit()
                return "failed", str(exc)

    if not vector_store.is_available:
        vector_store.initialize()
    if not vector_store.is_available:
        doc.embedding_status = "failed"
        db.commit()
        return "failed", f"Vector store unavailable: {vector_store.status}"

    # Clear old points for this document first to avoid stale vectors across model switches
    vector_store.delete_document_points(doc.id)
    points = [
        {
            "id": chunk.id,
            "vector": vector,
            "payload": {
                "chunk_id": chunk.id,
                "document_id": doc.id,
                "subject_id": doc.subject_id,
                "unit_id": doc.unit_id,
                "topic_id": doc.topic_id,
                "page_number": chunk.page_number,
                "category": doc.category,
                "file_ext": doc.file_ext,
                "filename": doc.original_filename,
                "section_title": chunk.section_title,
                "embedding_model": emb.model,
            },
        }
        for chunk, vector in zip(chunks, emb.vectors)
    ]
    vector_store.upsert_chunks(dimension=emb.dimension, points=points)
    for chunk in chunks:
        chunk.is_embedded = True
        chunk.embedding_model = emb.model
    doc.embedding_status = "completed"
    try:
        from app.services.usage_stats_service import estimate_tokens, record_usage_event

        est_local = sum(estimate_tokens(t) for t in texts_to_embed)
        used_tokens = int(getattr(emb, "total_tokens", 0) or est_local)
        used_estimated = bool(getattr(emb, "tokens_estimated", True))
        used_local = emb_provider is None or emb.model == DEFAULT_LOCAL_EMBEDDING_MODEL or (
            emb_provider is not None and emb_provider.provider_type == "local_fastembed"
        )
        record_usage_event(
            db,
            purpose="embeddings",
            provider_name="Local FastEmbed" if used_local else (emb_provider.name if emb_provider else "Embeddings"),
            model=emb.model,
            is_local=used_local,
            subject_id=doc.subject_id,
            input_tokens=used_tokens,
            output_tokens=0,
            total_tokens=used_tokens,
            tokens_estimated=used_estimated,
            duration_ms=0,
            commit=False,
        )
    except Exception:
        pass
    db.commit()
    return "completed", fallback_note


def sync_document_metadata_to_index(db: Session, doc: Document, vector_store: QdrantLocalAdapter) -> None:
    """Propagates subject/unit/topic/category edits to chunks and FTS5 without full re-parse."""
    db.query(DocumentChunk).filter(DocumentChunk.document_id == doc.id).update(
        {
            DocumentChunk.subject_id: doc.subject_id,
            DocumentChunk.unit_id: doc.unit_id,
            DocumentChunk.topic_id: doc.topic_id,
        }
    )
    delete_document_fts(db, doc.id)
    chunks = db.query(DocumentChunk).filter(DocumentChunk.document_id == doc.id).all()
    insert_chunk_fts_rows(
        db,
        [
            {
                "chunk_id": c.id,
                "document_id": doc.id,
                "subject_id": doc.subject_id or "",
                "content": c.content,
                "section_title": c.section_title or "",
                "filename": doc.original_filename,
            }
            for c in chunks
        ],
    )
    db.commit()
    # Sync updated metadata straight into Qdrant payloads so filtered vector search never drifts
    if doc.embedding_status == "completed" and chunks:
        vector_store.update_document_payload(
            doc.id,
            {
                "subject_id": doc.subject_id,
                "unit_id": doc.unit_id,
                "topic_id": doc.topic_id,
                "category": doc.category,
                "filename": doc.original_filename,
            },
        )


def cleanup_document_files(data_dir: Path, doc_id: str, stored_path: str | None = None) -> None:
    import shutil

    upload_folder = data_dir / "uploads" / doc_id
    if upload_folder.exists():
        shutil.rmtree(upload_folder, ignore_errors=True)
    assets_folder = data_dir / "extracted_assets" / doc_id
    if assets_folder.exists():
        shutil.rmtree(assets_folder, ignore_errors=True)
    if stored_path:
        target = data_dir / stored_path
        if target.is_file():
            target.unlink(missing_ok=True)
