from __future__ import annotations

from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from app.core.config import Settings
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

    recent_jobs = list_jobs(db, limit=20)
    active_jobs = [
        j
        for j in recent_jobs
        if j.status in ("queued", "processing", "extracting", "chunking", "indexing")
    ]
    if not active_jobs:
        # Show latest job per document (up to 4) so superseded failures never reappear as "Needs retry"
        seen_docs: set[str] = set()
        deduped = []
        for j in recent_jobs:
            key = j.document_id or j.id
            if key in seen_docs:
                continue
            seen_docs.add(key)
            deduped.append(j)
            if len(deduped) >= 4:
                break
        active_jobs = deduped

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
    )


def quick_search(db: Session, query: str, settings: Settings | None = None) -> QuickSearchResponse:
    from app.models.academic import SyllabusUnit
    from app.models.chat import AIProviderConfig, Conversation, Message
    from app.modules.registry import build_default_registry
    from app.services.settings_service import list_local_backups

    q = query.strip()
    if not q:
        return QuickSearchResponse(query="")
    pattern = f"%{q}%"
    q_low = q.lower()

    # 1. Semesters
    sem_rows = (
        db.query(Semester)
        .filter((Semester.name.ilike(pattern)) | (Semester.academic_year.ilike(pattern)))
        .limit(5)
        .all()
    )
    semesters = [
        QuickSearchItem(
            id=sem.id,
            type="semester",
            title=sem.name,
            subtitle=sem.academic_year or "Semester",
            href="/workspace",
            meta="Current" if sem.is_current else None,
        )
        for sem in sem_rows
    ]

    # 2. Subjects
    subj_rows = (
        db.query(Subject)
        .filter(
            (Subject.name.ilike(pattern))
            | (Subject.code.ilike(pattern))
            | (Subject.description.ilike(pattern))
            | (Subject.exam_info.ilike(pattern))
        )
        .limit(6)
        .all()
    )
    subject_map = {s.id: s.name for s in db.query(Subject.id, Subject.name).all()}
    subjects = [
        QuickSearchItem(
            id=s.id,
            type="subject",
            title=s.name,
            subtitle=s.code or (s.description or "Subject")[:80],
            href=f"/workspace/{s.id}",
            meta=s.color_token,
        )
        for s in subj_rows
    ]

    # 3. Syllabus Units
    unit_rows = (
        db.query(SyllabusUnit, Subject.name)
        .join(Subject, Subject.id == SyllabusUnit.subject_id)
        .filter((SyllabusUnit.title.ilike(pattern)) | (SyllabusUnit.description.ilike(pattern)))
        .limit(6)
        .all()
    )
    units = [
        QuickSearchItem(
            id=u.id,
            type="unit",
            title=f"Unit {u.unit_number}: {u.title}",
            subtitle=sname,
            href=f"/workspace/{u.subject_id}?tab=syllabus",
            meta=f"{u.weightage:g}%" if u.weightage is not None else "Unit",
        )
        for u, sname in unit_rows
    ]

    # 4. Syllabus Topics
    topic_rows = (
        db.query(SyllabusTopic, Subject.name)
        .join(Subject, Subject.id == SyllabusTopic.subject_id)
        .filter((SyllabusTopic.title.ilike(pattern)) | (SyllabusTopic.description.ilike(pattern)))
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

    # 5. Library Documents
    doc_rows = (
        db.query(Document)
        .filter((Document.original_filename.ilike(pattern)) | (Document.category.ilike(pattern)))
        .order_by(desc(Document.uploaded_at))
        .limit(8)
        .all()
    )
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

    # 6. Indexed Document Content (FTS5)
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

    # 7. AI Chat Conversations
    conv_rows = (
        db.query(Conversation)
        .filter(Conversation.title.ilike(pattern))
        .order_by(desc(Conversation.is_pinned), desc(Conversation.updated_at))
        .limit(6)
        .all()
    )
    conversations = [
        QuickSearchItem(
            id=c.id,
            type="conversation",
            title=c.title,
            subtitle=subject_map.get(c.subject_id or "", "AI Study Chat"),
            href=f"/chat/{c.id}",
            meta="Pinned" if c.is_pinned else "Chat",
        )
        for c in conv_rows
    ]

    # 8. Inside Past Chat Messages
    msg_rows = (
        db.query(Message, Conversation.title)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .filter(
            Message.content.ilike(pattern),
            (Message.error_message.is_(None)) | (Message.error_message != "syllabus_gap_pending"),
        )
        .order_by(desc(Message.created_at))
        .limit(6)
        .all()
    )
    messages = [
        QuickSearchItem(
            id=m.id,
            type="message",
            title=ctitle,
            subtitle=(m.content or "").replace("\n", " ").strip()[:130],
            href=f"/chat/{m.conversation_id}",
            meta="You" if m.role == "user" else "AI",
        )
        for m, ctitle in msg_rows
    ]

    # 9. AI Providers (never expose secrets!)
    prov_rows = (
        db.query(AIProviderConfig)
        .filter(
            (AIProviderConfig.name.ilike(pattern))
            | (AIProviderConfig.provider_type.ilike(pattern))
            | (AIProviderConfig.chat_model.ilike(pattern))
            | (AIProviderConfig.image_model.ilike(pattern))
            | (AIProviderConfig.embedding_model.ilike(pattern))
        )
        .limit(6)
        .all()
    )
    providers = [
        QuickSearchItem(
            id=p.id,
            type="provider",
            title=p.name,
            subtitle=", ".join(x for x in (p.chat_model, p.image_model, p.embedding_model) if x)
            or p.provider_type,
            href="/settings?tab=providers",
            meta="Local" if p.is_local else "API",
        )
        for p in prov_rows
    ]

    # 10. Modules Registry
    modules: list[QuickSearchItem] = []
    for manifest in build_default_registry().list_manifests():
        hay = f"{manifest.name} {manifest.description} {manifest.category} {' '.join(manifest.capabilities)}".lower()
        if q_low in hay:
            modules.append(
                QuickSearchItem(
                    id=manifest.id,
                    type="module",
                    title=manifest.name,
                    subtitle=manifest.description[:110],
                    href="/modules",
                    meta="Core" if manifest.is_core else f"Phase {manifest.phase}",
                )
            )
            if len(modules) >= 6:
                break

    # 11. Local Backups
    backups: list[QuickSearchItem] = []
    if settings is not None:
        for b in list_local_backups(settings):
            if q_low in b.filename.lower() or "backup" in q_low:
                backups.append(
                    QuickSearchItem(
                        id=b.filename,
                        type="backup",
                        title=b.filename,
                        subtitle=f"{b.size_bytes / (1024 * 1024):.1f} MB local archive",
                        href="/settings?tab=storage",
                        meta="ZIP",
                    )
                )
                if len(backups) >= 5:
                    break

    return QuickSearchResponse(
        query=q,
        semesters=semesters,
        subjects=subjects,
        units=units,
        topics=topics,
        documents=documents,
        content_hits=content_hits,
        conversations=conversations,
        messages=messages,
        providers=providers,
        modules=modules,
        backups=backups,
    )
