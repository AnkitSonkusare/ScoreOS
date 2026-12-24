from __future__ import annotations

from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.document_processing.ocr.provider import get_ocr_provider
from app.models.academic import Semester, Subject, SyllabusTopic
from app.models.document import Document, DocumentChunk, ProcessingJob
from app.models.system import ActivityLog
from app.schemas.rag import QuickSearchItem, QuickSearchResponse
from app.schemas.system import ActivityOut, DashboardSummaryOut, DocTypeCount
from app.services.academic_service import serialize_subject
from app.services.chat_service import get_active_chat_provider, get_active_embedding_provider
from app.services.document_service import list_jobs, serialize_document


def get_dashboard_summary(db: Session, settings: Settings) -> DashboardSummaryOut:
    subjects_count = db.query(Subject).count()
    documents_count = db.query(Document).count()
    indexed_documents_count = db.query(Document).filter(Document.status == "completed").count()
    processing_documents_count = (
        db.query(Document)
        .filter(Document.status.in_(["uploaded", "queued", "processing", "extracting", "chunking", "indexing"]))
        .count()
    )
    failed_documents_count = db.query(Document).filter(Document.status == "failed").count()
    topics_count = db.query(SyllabusTopic).count()
    completed_topics_count = (
        db.query(SyllabusTopic).filter(SyllabusTopic.status == "completed").count()
    )
    chunks_count = db.query(DocumentChunk).count()
    embedded_chunks_count = (
        db.query(DocumentChunk).filter(DocumentChunk.is_embedded.is_(True)).count()
    )

    current_sem = db.query(Semester).filter(Semester.is_current.is_(True)).first()
    if current_sem is None:
        current_sem = db.query(Semester).order_by(Semester.sort_order, Semester.created_at).first()
    current_semester_dict = (
        {
            "id": current_sem.id,
            "name": current_sem.name,
            "academic_year": current_sem.academic_year,
        }
        if current_sem
        else None
    )

    recent_subj_rows = (
        db.query(Subject)
        .order_by(desc(Subject.last_accessed_at), desc(Subject.updated_at))
        .limit(6)
        .all()
    )
    recent_subjects = [serialize_subject(db, s) for s in recent_subj_rows]

    subject_map = {s.id: s.name for s in db.query(Subject.id, Subject.name).all()}
    recent_doc_rows = (
        db.query(Document).order_by(desc(Document.uploaded_at)).limit(6).all()
    )
    recent_documents = [serialize_document(db, d, subject_map) for d in recent_doc_rows]

    active_jobs = [
        j
        for j in list_jobs(db, limit=12)
        if j.status in ("queued", "processing", "extracting", "chunking", "indexing")
    ]
    if not active_jobs:
        # Show up to 4 most recent completed/failed jobs so Processing Activity stays informative
        active_jobs = list_jobs(db, limit=4)

    activity_rows = (
        db.query(ActivityLog).order_by(desc(ActivityLog.created_at)).limit(8).all()
    )
    recent_activity = [
        ActivityOut(
            id=a.id,
            event_type=a.event_type,
            entity_type=a.entity_type,
            entity_id=a.entity_id,
            subject_id=a.subject_id,
            title=a.title,
            detail=a.detail,
            created_at=a.created_at,
        )
        for a in activity_rows
    ]

    type_rows = (
        db.query(Document.file_ext, func.count(Document.id))
        .group_by(Document.file_ext)
        .order_by(desc(func.count(Document.id)))
        .all()
    )
    doc_type_breakdown = [DocTypeCount(file_ext=ext, count=cnt) for ext, cnt in type_rows]

    chat_p = get_active_chat_provider(db)
    emb_p = get_active_embedding_provider(db)
    ocr = get_ocr_provider(settings.ocr_engine)

    return DashboardSummaryOut(
        subjects_count=subjects_count,
        documents_count=documents_count,
        indexed_documents_count=indexed_documents_count,
        processing_documents_count=processing_documents_count,
        failed_documents_count=failed_documents_count,
        topics_count=topics_count,
        completed_topics_count=completed_topics_count,
        chunks_count=chunks_count,
        embedded_chunks_count=embedded_chunks_count,
        current_semester=current_semester_dict,
        recent_subjects=recent_subjects,
        recent_documents=recent_documents,
        active_jobs=active_jobs,
        recent_activity=recent_activity,
        doc_type_breakdown=doc_type_breakdown,
        ai_chat_configured=chat_p is not None,
        ai_chat_provider_name=chat_p.name if chat_p else None,
        ai_chat_model=chat_p.chat_model if chat_p else None,
        embedding_configured=emb_p is not None,
        embedding_provider_name=emb_p.name if emb_p else None,
        embedding_model=emb_p.embedding_model if emb_p else None,
        ocr_engine_active=ocr.name if ocr.is_available else "none",
    )


def quick_search(db: Session, query: str) -> QuickSearchResponse:
    q = query.strip()
    if not q:
        return QuickSearchResponse(query="", subjects=[], topics=[], documents=[])
    pattern = f"%{q}%"

    subj_rows = (
        db.query(Subject)
        .filter((Subject.name.ilike(pattern)) | (Subject.code.ilike(pattern)))
        .limit(6)
        .all()
    )
    subjects = [
        QuickSearchItem(
            id=s.id,
            type="subject",
            title=s.name,
            subtitle=s.code or "Subject",
            href=f"/workspace/{s.id}",
            meta=s.color_token,
        )
        for s in subj_rows
    ]

    topic_rows = (
        db.query(SyllabusTopic, Subject.name)
        .join(Subject, Subject.id == SyllabusTopic.subject_id)
        .filter(SyllabusTopic.title.ilike(pattern))
        .limit(6)
        .all()
    )
    topics = [
        QuickSearchItem(
            id=t.id,
            type="topic",
            title=t.title,
            subtitle=sname,
            href=f"/workspace/{t.subject_id}?tab=syllabus",
            meta=t.status,
        )
        for t, sname in topic_rows
    ]

    doc_rows = (
        db.query(Document)
        .filter(Document.original_filename.ilike(pattern))
        .order_by(desc(Document.uploaded_at))
        .limit(8)
        .all()
    )
    subject_map = {s.id: s.name for s in db.query(Subject.id, Subject.name).all()}
    documents = [
        QuickSearchItem(
            id=d.id,
            type="document",
            title=d.original_filename,
            subtitle=subject_map.get(d.subject_id or "", "Library"),
            href=f"/library?doc={d.id}",
            meta=d.file_ext.upper(),
        )
        for d in doc_rows
    ]

    from app.rag.retrievers.hybrid import search_fts5

    raw_content_hits = search_fts5(db, query=q, limit=6)
    content_hits = [
        QuickSearchItem(
            id=h["chunk_id"],
            type="content",
            title=h["section_title"] or h["filename"],
            subtitle=(h["content"] or "").replace("\n", " ").strip()[:120],
            href=f"/library?doc={h['document_id']}",
            meta=f"p.{h['page_number']}" if h.get("page_number") else h["filename"][:18],
        )
        for h in raw_content_hits
    ]

    return QuickSearchResponse(
        query=q,
        subjects=subjects,
        topics=topics,
        documents=documents,
        content_hits=content_hits,
    )
