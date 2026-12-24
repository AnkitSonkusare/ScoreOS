from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.academic import Semester, Subject, SyllabusTopic, SyllabusUnit
from app.models.document import Document
from app.schemas.academic import (
    SemesterCreate,
    SemesterOut,
    SemesterUpdate,
    SubjectCreate,
    SubjectDetailOut,
    SubjectOut,
    SubjectUpdate,
    TopicCreate,
    TopicOut,
    TopicUpdate,
    UnitCreate,
    UnitOut,
    UnitUpdate,
)
from app.services.settings_service import log_activity


def list_semesters(db: Session) -> list[SemesterOut]:
    counts = dict(
        db.query(Subject.semester_id, func.count(Subject.id))
        .filter(Subject.semester_id.isnot(None))
        .group_by(Subject.semester_id)
        .all()
    )
    rows = db.query(Semester).order_by(Semester.sort_order, Semester.created_at).all()
    return [
        SemesterOut(
            id=r.id,
            name=r.name,
            academic_year=r.academic_year,
            is_current=r.is_current,
            sort_order=r.sort_order,
            subject_count=counts.get(r.id, 0),
            created_at=r.created_at,
            updated_at=r.updated_at,
        )
        for r in rows
    ]


def create_semester(db: Session, payload: SemesterCreate) -> SemesterOut:
    if payload.is_current:
        db.query(Semester).update({Semester.is_current: False})
    row = Semester(**payload.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    return SemesterOut(
        id=row.id,
        name=row.name,
        academic_year=row.academic_year,
        is_current=row.is_current,
        sort_order=row.sort_order,
        subject_count=0,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def update_semester(db: Session, semester_id: str, payload: SemesterUpdate) -> SemesterOut:
    row = db.query(Semester).filter(Semester.id == semester_id).first()
    if not row:
        raise NotFoundError("Semester", semester_id)
    data = payload.model_dump(exclude_unset=True)
    if data.get("is_current") is True:
        db.query(Semester).filter(Semester.id != semester_id).update({Semester.is_current: False})
    for k, v in data.items():
        setattr(row, k, v)
    db.commit()
    db.refresh(row)
    cnt = db.query(Subject).filter(Subject.semester_id == row.id).count()
    return SemesterOut(
        id=row.id,
        name=row.name,
        academic_year=row.academic_year,
        is_current=row.is_current,
        sort_order=row.sort_order,
        subject_count=cnt,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def delete_semester(db: Session, semester_id: str) -> None:
    row = db.query(Semester).filter(Semester.id == semester_id).first()
    if not row:
        raise NotFoundError("Semester", semester_id)
    db.delete(row)
    db.commit()


def serialize_subject(db: Session, subject: Subject) -> SubjectOut:
    unit_count = db.query(SyllabusUnit).filter(SyllabusUnit.subject_id == subject.id).count()
    topic_count = db.query(SyllabusTopic).filter(SyllabusTopic.subject_id == subject.id).count()
    completed_topic_count = (
        db.query(SyllabusTopic)
        .filter(SyllabusTopic.subject_id == subject.id, SyllabusTopic.status == "completed")
        .count()
    )
    doc_count = db.query(Document).filter(Document.subject_id == subject.id).count()
    indexed_doc_count = (
        db.query(Document)
        .filter(Document.subject_id == subject.id, Document.status == "completed")
        .count()
    )
    semester_name = subject.semester.name if subject.semester else None
    return SubjectOut(
        id=subject.id,
        semester_id=subject.semester_id,
        semester_name=semester_name,
        name=subject.name,
        code=subject.code,
        description=subject.description,
        color_token=subject.color_token,
        credits=subject.credits,
        max_marks=subject.max_marks,
        internal_marks_max=subject.internal_marks_max,
        external_marks_max=subject.external_marks_max,
        exam_date=subject.exam_date,
        exam_info=subject.exam_info,
        target_marks=subject.target_marks,
        unit_count=unit_count,
        topic_count=topic_count,
        completed_topic_count=completed_topic_count,
        document_count=doc_count,
        indexed_document_count=indexed_doc_count,
        last_accessed_at=subject.last_accessed_at,
        created_at=subject.created_at,
        updated_at=subject.updated_at,
    )


def list_subjects(
    db: Session,
    *,
    semester_id: str | None = None,
    search: str | None = None,
) -> list[SubjectOut]:
    query = db.query(Subject)
    if semester_id:
        query = query.filter(Subject.semester_id == semester_id)
    if search:
        pattern = f"%{search.strip()}%"
        query = query.filter((Subject.name.ilike(pattern)) | (Subject.code.ilike(pattern)))
    rows = query.order_by(Subject.updated_at.desc()).all()
    return [serialize_subject(db, s) for s in rows]


def create_subject(db: Session, payload: SubjectCreate) -> SubjectOut:
    if payload.semester_id:
        if not db.query(Semester).filter(Semester.id == payload.semester_id).first():
            raise NotFoundError("Semester", payload.semester_id)
    row = Subject(**payload.model_dump(), last_accessed_at=datetime.now(timezone.utc))
    db.add(row)
    db.flush()
    log_activity(
        db,
        event_type="subject_created",
        entity_type="subject",
        entity_id=row.id,
        subject_id=row.id,
        title=f"Created subject {row.name}",
        detail=row.code or None,
    )
    db.commit()
    db.refresh(row)
    return serialize_subject(db, row)


def get_subject_detail(db: Session, subject_id: str) -> SubjectDetailOut:
    subject = db.query(Subject).filter(Subject.id == subject_id).first()
    if not subject:
        raise NotFoundError("Subject", subject_id)
    base = serialize_subject(db, subject)
    units = get_syllabus_tree(db, subject_id)
    return SubjectDetailOut(**base.model_dump(), units=units)


def update_subject(db: Session, subject_id: str, payload: SubjectUpdate) -> SubjectOut:
    subject = db.query(Subject).filter(Subject.id == subject_id).first()
    if not subject:
        raise NotFoundError("Subject", subject_id)
    data = payload.model_dump(exclude_unset=True)
    if "semester_id" in data and data["semester_id"]:
        if not db.query(Semester).filter(Semester.id == data["semester_id"]).first():
            raise NotFoundError("Semester", data["semester_id"])
    for k, v in data.items():
        setattr(subject, k, v)
    log_activity(
        db,
        event_type="subject_updated",
        entity_type="subject",
        entity_id=subject.id,
        subject_id=subject.id,
        title=f"Updated subject {subject.name}",
    )
    db.commit()
    db.refresh(subject)
    return serialize_subject(db, subject)


def touch_subject(db: Session, subject_id: str) -> None:
    subject = db.query(Subject).filter(Subject.id == subject_id).first()
    if not subject:
        raise NotFoundError("Subject", subject_id)
    subject.last_accessed_at = datetime.now(timezone.utc)
    db.commit()


def delete_subject(db: Session, subject_id: str, *, vector_store: object = None) -> None:
    from app.database.fts import delete_document_fts, insert_chunk_fts_rows
    from app.models.document import Document, DocumentChunk

    subject = db.query(Subject).filter(Subject.id == subject_id).first()
    if not subject:
        raise NotFoundError("Subject", subject_id)
    name = subject.name
    # Preserve uploaded documents in the library by unlinking across DB, FTS5, and Qdrant
    affected_chunks = (
        db.query(DocumentChunk).filter(DocumentChunk.subject_id == subject_id).all()
    )
    affected_doc_ids = {c.document_id for c in affected_chunks}
    for c in affected_chunks:
        c.subject_id = None
        c.unit_id = None
        c.topic_id = None
    db.delete(subject)
    log_activity(
        db,
        event_type="subject_deleted",
        entity_type="subject",
        title=f"Deleted subject {name}",
        detail="Associated library documents were preserved.",
    )
    db.commit()

    if affected_doc_ids:
        doc_names = {
            d.id: d.original_filename
            for d in db.query(Document.id, Document.original_filename)
            .filter(Document.id.in_(affected_doc_ids))
            .all()
        }
        for did in affected_doc_ids:
            delete_document_fts(db, did)
            d_chunks = db.query(DocumentChunk).filter(DocumentChunk.document_id == did).all()
            insert_chunk_fts_rows(
                db,
                [
                    {
                        "chunk_id": ch.id,
                        "document_id": ch.document_id,
                        "subject_id": "",
                        "content": ch.content,
                        "section_title": ch.section_title or "",
                        "filename": doc_names.get(did, ""),
                    }
                    for ch in d_chunks
                ],
            )
        db.commit()
    if vector_store is not None and hasattr(vector_store, "clear_filter_field"):
        vector_store.clear_filter_field("subject_id", subject_id)  # type: ignore[union-attr]


def get_syllabus_tree(db: Session, subject_id: str) -> list[UnitOut]:
    if not db.query(Subject).filter(Subject.id == subject_id).first():
        raise NotFoundError("Subject", subject_id)

    doc_counts = dict(
        db.query(Document.topic_id, func.count(Document.id))
        .filter(Document.subject_id == subject_id, Document.topic_id.isnot(None))
        .group_by(Document.topic_id)
        .all()
    )
    units = (
        db.query(SyllabusUnit)
        .filter(SyllabusUnit.subject_id == subject_id)
        .order_by(SyllabusUnit.sort_order, SyllabusUnit.unit_number, SyllabusUnit.created_at)
        .all()
    )
    out: list[UnitOut] = []
    for u in units:
        topics_out = [
            TopicOut(
                id=t.id,
                subject_id=t.subject_id,
                unit_id=t.unit_id,
                parent_topic_id=t.parent_topic_id,
                title=t.title,
                description=t.description,
                status=t.status,  # type: ignore[arg-type]
                sort_order=t.sort_order,
                document_count=doc_counts.get(t.id, 0),
                last_studied_at=t.last_studied_at,
                created_at=t.created_at,
                updated_at=t.updated_at,
            )
            for t in u.topics
        ]
        out.append(
            UnitOut(
                id=u.id,
                subject_id=u.subject_id,
                unit_number=u.unit_number,
                title=u.title,
                description=u.description,
                weightage=u.weightage,
                sort_order=u.sort_order,
                topics=topics_out,
                created_at=u.created_at,
                updated_at=u.updated_at,
            )
        )
    return out


def create_unit(db: Session, subject_id: str, payload: UnitCreate) -> UnitOut:
    subject = db.query(Subject).filter(Subject.id == subject_id).first()
    if not subject:
        raise NotFoundError("Subject", subject_id)
    sort_order = payload.sort_order if payload.sort_order is not None else payload.unit_number
    unit = SyllabusUnit(
        subject_id=subject_id,
        unit_number=payload.unit_number,
        title=payload.title,
        description=payload.description,
        weightage=payload.weightage,
        sort_order=sort_order,
    )
    db.add(unit)
    db.flush()
    log_activity(
        db,
        event_type="syllabus_updated",
        entity_type="unit",
        entity_id=unit.id,
        subject_id=subject_id,
        title=f"Added Unit {unit.unit_number}: {unit.title}",
        detail=subject.name,
    )
    db.commit()
    db.refresh(unit)
    return UnitOut(
        id=unit.id,
        subject_id=unit.subject_id,
        unit_number=unit.unit_number,
        title=unit.title,
        description=unit.description,
        weightage=unit.weightage,
        sort_order=unit.sort_order,
        topics=[],
        created_at=unit.created_at,
        updated_at=unit.updated_at,
    )


def update_unit(db: Session, unit_id: str, payload: UnitUpdate) -> UnitOut:
    unit = db.query(SyllabusUnit).filter(SyllabusUnit.id == unit_id).first()
    if not unit:
        raise NotFoundError("Syllabus unit", unit_id)
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(unit, k, v)
    db.commit()
    db.refresh(unit)
    return UnitOut(
        id=unit.id,
        subject_id=unit.subject_id,
        unit_number=unit.unit_number,
        title=unit.title,
        description=unit.description,
        weightage=unit.weightage,
        sort_order=unit.sort_order,
        topics=[
            TopicOut(
                id=t.id,
                subject_id=t.subject_id,
                unit_id=t.unit_id,
                parent_topic_id=t.parent_topic_id,
                title=t.title,
                description=t.description,
                status=t.status,  # type: ignore[arg-type]
                sort_order=t.sort_order,
                document_count=0,
                last_studied_at=t.last_studied_at,
                created_at=t.created_at,
                updated_at=t.updated_at,
            )
            for t in unit.topics
        ],
        created_at=unit.created_at,
        updated_at=unit.updated_at,
    )


def delete_unit(db: Session, unit_id: str, *, vector_store: object = None) -> None:
    from app.models.document import DocumentChunk

    unit = db.query(SyllabusUnit).filter(SyllabusUnit.id == unit_id).first()
    if not unit:
        raise NotFoundError("Syllabus unit", unit_id)
    db.query(DocumentChunk).filter(DocumentChunk.unit_id == unit_id).update(
        {DocumentChunk.unit_id: None, DocumentChunk.topic_id: None}
    )
    db.delete(unit)
    db.commit()
    if vector_store is not None and hasattr(vector_store, "clear_filter_field"):
        vector_store.clear_filter_field("unit_id", unit_id)  # type: ignore[union-attr]


def create_topic(db: Session, unit_id: str, payload: TopicCreate) -> TopicOut:
    unit = db.query(SyllabusUnit).filter(SyllabusUnit.id == unit_id).first()
    if not unit:
        raise NotFoundError("Syllabus unit", unit_id)
    topic = SyllabusTopic(
        subject_id=unit.subject_id,
        unit_id=unit.id,
        parent_topic_id=payload.parent_topic_id,
        title=payload.title,
        description=payload.description,
        status=payload.status,
        sort_order=payload.sort_order,
    )
    db.add(topic)
    db.flush()
    log_activity(
        db,
        event_type="syllabus_updated",
        entity_type="topic",
        entity_id=topic.id,
        subject_id=unit.subject_id,
        title=f"Added topic: {topic.title}",
        detail=f"Unit {unit.unit_number}",
    )
    db.commit()
    db.refresh(topic)
    return TopicOut(
        id=topic.id,
        subject_id=topic.subject_id,
        unit_id=topic.unit_id,
        parent_topic_id=topic.parent_topic_id,
        title=topic.title,
        description=topic.description,
        status=topic.status,  # type: ignore[arg-type]
        sort_order=topic.sort_order,
        document_count=0,
        last_studied_at=topic.last_studied_at,
        created_at=topic.created_at,
        updated_at=topic.updated_at,
    )


def update_topic(db: Session, topic_id: str, payload: TopicUpdate) -> TopicOut:
    topic = db.query(SyllabusTopic).filter(SyllabusTopic.id == topic_id).first()
    if not topic:
        raise NotFoundError("Syllabus topic", topic_id)
    data = payload.model_dump(exclude_unset=True)
    if data.get("status") == "in_progress":
        topic.last_studied_at = datetime.now(timezone.utc)
    for k, v in data.items():
        setattr(topic, k, v)
    db.commit()
    db.refresh(topic)
    doc_cnt = db.query(Document).filter(Document.topic_id == topic.id).count()
    return TopicOut(
        id=topic.id,
        subject_id=topic.subject_id,
        unit_id=topic.unit_id,
        parent_topic_id=topic.parent_topic_id,
        title=topic.title,
        description=topic.description,
        status=topic.status,  # type: ignore[arg-type]
        sort_order=topic.sort_order,
        document_count=doc_cnt,
        last_studied_at=topic.last_studied_at,
        created_at=topic.created_at,
        updated_at=topic.updated_at,
    )


def delete_topic(db: Session, topic_id: str, *, vector_store: object = None) -> None:
    from app.models.document import DocumentChunk

    topic = db.query(SyllabusTopic).filter(SyllabusTopic.id == topic_id).first()
    if not topic:
        raise NotFoundError("Syllabus topic", topic_id)
    db.query(DocumentChunk).filter(DocumentChunk.topic_id == topic_id).update(
        {DocumentChunk.topic_id: None}
    )
    db.delete(topic)
    db.commit()
    if vector_store is not None and hasattr(vector_store, "clear_filter_field"):
        vector_store.clear_filter_field("topic_id", topic_id)  # type: ignore[union-attr]
