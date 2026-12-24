from __future__ import annotations

import json
from typing import Any

from fastapi import UploadFile
from sqlalchemy import asc, desc
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import NotFoundError, ScoreOSError
from app.database.fts import delete_document_fts
from app.document_processing.indexing.indexer import (
    cleanup_document_files,
    sync_document_metadata_to_index,
)
from app.document_processing.validators import validate_upload
from app.document_processing.worker import ProcessingWorker
from app.models.academic import Subject
from app.models.document import (
    Document,
    DocumentAsset,
    DocumentChunk,
    DocumentPage,
    ProcessingJob,
)
from app.rag.vector_store import QdrantLocalAdapter
from app.schemas.document import (
    DocumentAssetOut,
    DocumentChunkOut,
    DocumentListResponse,
    DocumentOut,
    DocumentPageOut,
    DocumentUpdate,
    DocumentUploadItemResult,
    DocumentUploadResponse,
    ProcessingJobOut,
)
from app.services.settings_service import log_activity


def _effective_job_duration_ms(job: ProcessingJob) -> int | None:
    if job.duration_ms is not None:
        return job.duration_ms
    if job.started_at and job.completed_at:
        try:
            delta = (job.completed_at - job.started_at).total_seconds()
            if delta >= 0:
                return int(delta * 1000)
        except Exception:
            pass
    return None


def serialize_document(db: Session, doc: Document, subject_map: dict[str, str] | None = None) -> DocumentOut:
    subject_name: str | None = None
    if doc.subject_id:
        if subject_map is not None:
            subject_name = subject_map.get(doc.subject_id)
        else:
            s = db.query(Subject.name).filter(Subject.id == doc.subject_id).first()
            subject_name = s[0] if s else None

    try:
        warnings = json.loads(doc.warnings_json or "[]")
    except Exception:
        warnings = []
    try:
        metadata = json.loads(doc.metadata_json or "{}")
    except Exception:
        metadata = {}

    return DocumentOut(
        id=doc.id,
        subject_id=doc.subject_id,
        subject_name=subject_name,
        unit_id=doc.unit_id,
        topic_id=doc.topic_id,
        original_filename=doc.original_filename,
        mime_type=doc.mime_type,
        file_ext=doc.file_ext,
        file_size=doc.file_size,
        sha256_hash=doc.sha256_hash,
        category=doc.category,
        page_count=doc.page_count,
        word_count=doc.word_count,
        chunk_count=doc.chunk_count,
        asset_count=doc.asset_count,
        status=doc.status,
        progress=doc.progress,
        embedding_status=doc.embedding_status,
        ocr_used=doc.ocr_used,
        ocr_engine=doc.ocr_engine,
        error_message=doc.error_message,
        warnings=warnings if isinstance(warnings, list) else [],
        metadata=metadata if isinstance(metadata, dict) else {},
        uploaded_at=doc.uploaded_at,
        processed_at=doc.processed_at,
        processing_ms=doc.processing_ms,
        updated_at=doc.updated_at,
    )


def list_documents(
    db: Session,
    *,
    search: str | None = None,
    subject_id: str | None = None,
    unit_id: str | None = None,
    topic_id: str | None = None,
    file_ext: str | None = None,
    category: str | None = None,
    status: str | None = None,
    sort: str = "uploaded_desc",
    limit: int = 100,
    offset: int = 0,
) -> DocumentListResponse:
    query = db.query(Document)
    if search:
        pattern = f"%{search.strip()}%"
        query = query.filter(Document.original_filename.ilike(pattern))
    if subject_id:
        if subject_id == "unassigned":
            query = query.filter(Document.subject_id.is_(None))
        else:
            query = query.filter(Document.subject_id == subject_id)
    if unit_id:
        query = query.filter(Document.unit_id == unit_id)
    if topic_id:
        query = query.filter(Document.topic_id == topic_id)
    if file_ext:
        query = query.filter(Document.file_ext == file_ext.lower().lstrip("."))
    if category:
        query = query.filter(Document.category == category)
    if status:
        query = query.filter(Document.status == status)

    total = query.count()
    sort_map = {
        "uploaded_desc": desc(Document.uploaded_at),
        "uploaded_asc": asc(Document.uploaded_at),
        "name_asc": asc(Document.original_filename),
        "name_desc": desc(Document.original_filename),
        "size_desc": desc(Document.file_size),
    }
    rows = query.order_by(sort_map.get(sort, desc(Document.uploaded_at))).offset(offset).limit(limit).all()
    subjects = {s.id: s.name for s in db.query(Subject.id, Subject.name).all()}
    return DocumentListResponse(
        items=[serialize_document(db, d, subjects) for d in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


async def upload_documents(
    db: Session,
    *,
    files: list[UploadFile],
    settings: Settings,
    worker: ProcessingWorker,
    subject_id: str | None = None,
    unit_id: str | None = None,
    topic_id: str | None = None,
    category: str = "lecture_notes",
    ocr_only: bool = False,
) -> DocumentUploadResponse:
    if subject_id and not db.query(Subject).filter(Subject.id == subject_id).first():
        raise NotFoundError("Subject", subject_id)

    results: list[DocumentUploadItemResult] = []
    accepted = 0
    duplicates = 0
    rejected = 0

    for upload in files:
        raw_name = upload.filename or "document"
        try:
            content = await upload.read()
            safe_name, ext, mime_type, digest = validate_upload(
                raw_name,
                content,
                settings.max_upload_bytes,
                declared_mime=upload.content_type,
            )
        except ScoreOSError as exc:
            rejected += 1
            results.append(
                DocumentUploadItemResult(
                    filename=raw_name, status="rejected", message=exc.message
                )
            )
            continue

        existing = db.query(Document).filter(Document.sha256_hash == digest).first()
        if existing is not None:
            duplicates += 1
            results.append(
                DocumentUploadItemResult(
                    filename=safe_name,
                    status="duplicate",
                    duplicate_of_id=existing.id,
                    document=serialize_document(db, existing),
                    message=f"Already uploaded as '{existing.original_filename}'. Skipped duplicate indexing.",
                )
            )
            continue

        doc = Document(
            subject_id=subject_id,
            unit_id=unit_id,
            topic_id=topic_id,
            original_filename=safe_name,
            stored_path="",
            mime_type=mime_type,
            file_ext=ext,
            file_size=len(content),
            sha256_hash=digest,
            category=category,
            status="uploaded",
            progress=0,
            embedding_status="pending",
        )
        db.add(doc)
        db.flush()

        folder = settings.uploads_dir / doc.id
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / safe_name
        dest.write_bytes(content)
        doc.stored_path = dest.relative_to(settings.data_dir).as_posix()
        doc.status = "queued"

        job = ProcessingJob(
            document_id=doc.id,
            job_type="ocr_only" if ocr_only else "ingest",
            status="queued",
            progress=0,
            stage_message="Queued for OCR only" if ocr_only else "Queued for extraction",
        )
        db.add(job)
        log_activity(
            db,
            event_type="document_uploaded",
            entity_type="document",
            entity_id=doc.id,
            subject_id=subject_id,
            title=f"Uploaded {safe_name}",
            detail=f"{ext.upper()} · {len(content) // 1024 or 1} KB",
        )
        db.commit()
        db.refresh(doc)
        db.refresh(job)

        await worker.enqueue(job.id)
        accepted += 1
        results.append(
            DocumentUploadItemResult(
                filename=safe_name,
                status="accepted",
                document=serialize_document(db, doc),
                message="Queued for processing",
            )
        )

    return DocumentUploadResponse(
        results=results,
        accepted_count=accepted,
        duplicate_count=duplicates,
        rejected_count=rejected,
    )


async def create_note_document(
    db: Session,
    *,
    title: str,
    content: str,
    settings: Settings,
    worker: ProcessingWorker,
    subject_id: str | None = None,
    unit_id: str | None = None,
    topic_id: str | None = None,
    category: str = "lecture_notes",
) -> DocumentOut:
    """Saves an AI-taught study note as a local Markdown file and queues it for RAG indexing."""
    import hashlib
    from app.document_processing.validators import sanitize_filename

    if subject_id and not db.query(Subject).filter(Subject.id == subject_id).first():
        raise NotFoundError("Subject", subject_id)

    clean_title = sanitize_filename(title).rstrip(".md")[:120] or "study_note"
    safe_name = f"{clean_title}.md"
    raw_bytes = f"# {title.strip()}\n\n{content.strip()}\n".encode("utf-8")
    digest = hashlib.sha256(raw_bytes).hexdigest()

    existing = db.query(Document).filter(Document.sha256_hash == digest).first()
    if existing is not None:
        return serialize_document(db, existing)

    doc = Document(
        subject_id=subject_id,
        unit_id=unit_id,
        topic_id=topic_id,
        original_filename=safe_name,
        stored_path="",
        mime_type="text/markdown",
        file_ext="md",
        file_size=len(raw_bytes),
        sha256_hash=digest,
        category=category or "lecture_notes",
        status="uploaded",
        progress=0,
        embedding_status="pending",
    )
    db.add(doc)
    db.flush()

    folder = settings.uploads_dir / doc.id
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / safe_name
    dest.write_bytes(raw_bytes)
    doc.stored_path = dest.relative_to(settings.data_dir).as_posix()
    doc.status = "queued"

    job = ProcessingJob(
        document_id=doc.id,
        job_type="ingest",
        status="queued",
        progress=0,
        stage_message="Queued for local indexing",
    )
    db.add(job)
    log_activity(
        db,
        event_type="note_saved",
        entity_type="document",
        entity_id=doc.id,
        subject_id=subject_id,
        title=f"Saved note: {safe_name}",
        detail=f"MD · {len(raw_bytes) // 1024 or 1} KB",
    )
    db.commit()
    db.refresh(doc)
    db.refresh(job)
    await worker.enqueue(job.id)
    return serialize_document(db, doc)


def get_document(db: Session, document_id: str) -> Document:
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise NotFoundError("Document", document_id)
    return doc


def update_document(
    db: Session,
    document_id: str,
    payload: DocumentUpdate,
    *,
    vector_store: QdrantLocalAdapter,
) -> DocumentOut:
    doc = get_document(db, document_id)
    data = payload.model_dump(exclude_unset=True)
    if "subject_id" in data and data["subject_id"]:
        if not db.query(Subject).filter(Subject.id == data["subject_id"]).first():
            raise NotFoundError("Subject", data["subject_id"])
    for k, v in data.items():
        setattr(doc, k, v)
    db.commit()
    db.refresh(doc)
    sync_document_metadata_to_index(db, doc, vector_store)
    return serialize_document(db, doc)


def delete_document(
    db: Session,
    document_id: str,
    *,
    settings: Settings,
    vector_store: QdrantLocalAdapter,
) -> None:
    doc = get_document(db, document_id)
    name = doc.original_filename
    stored_path = doc.stored_path
    vector_store.delete_document_points(doc.id)
    delete_document_fts(db, doc.id)
    db.delete(doc)
    log_activity(
        db,
        event_type="document_deleted",
        entity_type="document",
        title=f"Deleted {name}",
    )
    db.commit()
    cleanup_document_files(settings.data_dir, document_id, stored_path)


async def reprocess_document(
    db: Session,
    document_id: str,
    *,
    worker: ProcessingWorker,
    job_type: str = "reprocess",
) -> ProcessingJobOut:
    doc = get_document(db, document_id)
    if job_type != "embed_only":
        doc.status = "queued"
        doc.progress = 0
        doc.error_message = None
    job = ProcessingJob(
        document_id=doc.id,
        job_type=job_type,
        status="queued",
        progress=0,
        stage_message=(
            "Queued for Vision/OCR only (skipping chunking & embeddings)"
            if job_type == "ocr_only"
            else (
                "Queued for Vision AI handwriting OCR"
                if job_type == "vision_ocr"
                else ("Queued for embedding" if job_type == "embed_only" else "Queued for reprocessing")
            )
        ),
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    await worker.enqueue(job.id)
    return ProcessingJobOut(
        **{
            k: getattr(job, k)
            for k in (
                "id",
                "document_id",
                "job_type",
                "status",
                "progress",
                "stage_message",
                "error_message",
                "attempts",
                "started_at",
                "completed_at",
                "created_at",
                "updated_at",
            )
        },
        duration_ms=_effective_job_duration_ms(job),
        document_name=doc.original_filename,
    )


async def reindex_all_documents(
    db: Session,
    *,
    worker: ProcessingWorker,
    mode: str = "embed_only",
) -> int:
    docs = db.query(Document).all()
    count = 0
    for doc in docs:
        if mode == "embed_only" and doc.chunk_count == 0:
            continue
        await reprocess_document(db, doc.id, worker=worker, job_type=mode)
        count += 1
    return count


def get_document_pages(db: Session, document_id: str) -> list[DocumentPageOut]:
    get_document(db, document_id)
    pages = (
        db.query(DocumentPage)
        .filter(DocumentPage.document_id == document_id)
        .order_by(DocumentPage.page_number)
        .all()
    )
    assets_by_page: dict[int, str] = {}
    for a in (
        db.query(DocumentAsset)
        .filter(
            DocumentAsset.document_id == document_id,
            DocumentAsset.asset_type == "page_preview",
        )
        .all()
    ):
        if a.page_number is not None:
            assets_by_page[a.page_number] = f"/api/v1/assets/{a.id}/file"

    out: list[DocumentPageOut] = []
    for p in pages:
        try:
            tables: list[dict[str, Any]] = json.loads(p.tables_json or "[]")
        except Exception:
            tables = []
        preview_url = assets_by_page.get(p.page_number)
        if not preview_url and p.preview_path:
            preview_url = f"/api/v1/documents/{document_id}/pages/{p.page_number}/preview"
        out.append(
            DocumentPageOut(
                id=p.id,
                page_number=p.page_number,
                text_content=p.text_content,
                tables=tables,
                preview_url=preview_url,
                extraction_method=p.extraction_method,
                ocr_confidence=p.ocr_confidence,
                has_images=p.has_images,
                has_tables=p.has_tables,
                duration_ms=p.duration_ms,
                error_message=p.error_message,
            )
        )
    return out


def get_document_chunks(db: Session, document_id: str, limit: int = 200) -> list[DocumentChunkOut]:
    get_document(db, document_id)
    chunks = (
        db.query(DocumentChunk)
        .filter(DocumentChunk.document_id == document_id)
        .order_by(DocumentChunk.chunk_index)
        .limit(limit)
        .all()
    )
    return [
        DocumentChunkOut(
            id=c.id,
            page_number=c.page_number,
            chunk_index=c.chunk_index,
            section_title=c.section_title,
            chunk_type=c.chunk_type,
            content=c.content,
            token_estimate=c.token_estimate,
            is_embedded=c.is_embedded,
            embedding_model=c.embedding_model,
        )
        for c in chunks
    ]


def get_document_assets(db: Session, document_id: str) -> list[DocumentAssetOut]:
    get_document(db, document_id)
    assets = (
        db.query(DocumentAsset)
        .filter(DocumentAsset.document_id == document_id)
        .order_by(DocumentAsset.page_number, DocumentAsset.created_at)
        .all()
    )
    return [
        DocumentAssetOut(
            id=a.id,
            page_number=a.page_number,
            asset_type=a.asset_type,
            mime_type=a.mime_type,
            width=a.width,
            height=a.height,
            caption=a.caption,
            url=f"/api/v1/assets/{a.id}/file",
        )
        for a in assets
    ]


def list_jobs(db: Session, *, status: str | None = None, limit: int = 30) -> list[ProcessingJobOut]:
    q = db.query(ProcessingJob, Document.original_filename).join(
        Document, Document.id == ProcessingJob.document_id
    )
    if status:
        q = q.filter(ProcessingJob.status == status)
    rows = q.order_by(desc(ProcessingJob.updated_at)).limit(limit).all()
    return [
        ProcessingJobOut(
            id=job.id,
            document_id=job.document_id,
            document_name=fname,
            job_type=job.job_type,
            status=job.status,
            progress=job.progress,
            stage_message=job.stage_message,
            error_message=job.error_message,
            attempts=job.attempts,
            started_at=job.started_at,
            completed_at=job.completed_at,
            duration_ms=_effective_job_duration_ms(job),
            created_at=job.created_at,
            updated_at=job.updated_at,
        )
        for job, fname in rows
    ]
