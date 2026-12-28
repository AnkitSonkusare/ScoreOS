from __future__ import annotations

import asyncio
import json
import logging
from collections import OrderedDict
from typing import Any

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.core.secrets import SecretStore
from app.models.academic import Subject, SyllabusTopic, SyllabusUnit
from app.models.chat import AIProviderConfig
from app.models.document import Document, DocumentPage
from app.models.pyq import PyqAttempt, PyqCluster, PyqPaper, PyqQuestion, PyqQuestionTopic
from app.models.system import ModuleState
from app.rag.embeddings.client import embed_texts
from app.rag.embeddings.local_embedder import (
    DEFAULT_LOCAL_EMBEDDING_MODEL,
    embed_texts_local,
    get_default_fastembed_cache_dir,
    is_fastembed_model_cached,
)
from app.rag.vector_store import QdrantLocalAdapter
from app.schemas.pyq import (
    PyqAttemptCreate,
    PyqAttemptOut,
    PyqDraftOut,
    PyqPaperOut,
    PyqQuestionDraft,
    PyqQuestionOut,
    PyqQuestionUpdate,
)
from app.services.adaptive_service import upsert_knowledge_gap
from app.services.pyq.choice_rules import analyze_paper_marks
from app.services.pyq_clustering_service import embed_pyq_questions, recompute_subject_clusters
from app.services.pyq_validator import audit_pyq_draft, build_paper_labels_map, format_paper_label

logger = logging.getLogger(__name__)


def is_pyq_module_enabled(db: Session) -> bool:
    row = db.query(ModuleState).filter(ModuleState.module_id == "pyq_intelligence").first()
    if row is None:
        return True
    return bool(row.enabled)


_PAPER_AUDIT_CACHE: OrderedDict[str, tuple[str, int, int, list[Any], Any]] = OrderedDict()
_PAPER_AUDIT_CACHE_MAX = 128


def invalidate_paper_audit_cache(paper_id: str | None = None) -> None:
    if paper_id is None:
        _PAPER_AUDIT_CACHE.clear()
    else:
        _PAPER_AUDIT_CACHE.pop(paper_id, None)


def _serialize_paper_batched(
    p: PyqPaper,
    *,
    subjects_by_id: dict[str, str],
    docs_by_id: dict[str, str],
    paper_labels: dict[str, str],
    qs: list[PyqQuestion],
    topics_by_subject: dict[str, list[SyllabusTopic]],
    raw_text_by_doc: dict[str, str],
) -> PyqPaperOut:
    sname = subjects_by_id.get(p.subject_id)
    dname = docs_by_id.get(p.document_id) if p.document_id else None
    q_count = len(qs)
    e_count = sum(1 for q in qs if q.is_embedded)
    marks_sum = round(sum(float(q.marks or 0.0) for q in qs), 1)

    stamp = p.updated_at.isoformat() if p.updated_at else ""
    cached = _PAPER_AUDIT_CACHE.get(p.id)
    if cached and cached[0] == stamp and cached[1] == q_count:
        actionable_count, issues, marks_info = cached[2], cached[3], cached[4]
    else:
        raw_text = raw_text_by_doc.get(p.document_id, "") if p.document_id else ""
        draft_for_audit = PyqDraftOut(
            subject_id=p.subject_id,
            document_id=p.document_id,
            title=p.title,
            exam_name=p.exam_name,
            exam_year=p.exam_year,
            total_marks=p.total_marks,
            raw_text=raw_text,
            parser_used=p.parser_used,
            questions=[
                PyqQuestionDraft(
                    question_number=q.question_number,
                    sub_label=q.sub_label,
                    section=q.section,
                    page_number=q.page_number,
                    question_text=q.question_text,
                    marks=q.marks,
                    question_type=q.question_type,  # type: ignore[arg-type]
                    difficulty=q.difficulty,  # type: ignore[arg-type]
                    cognitive_level=q.cognitive_level,  # type: ignore[arg-type]
                    unit_id=q.unit_id,
                    topic_id=q.topic_id,
                )
                for q in qs
            ],
        )
        issues = audit_pyq_draft(
            draft_for_audit,
            subject_name=sname or "",
            topics=topics_by_subject.get(p.subject_id, []),
        )
        actionable_count = sum(1 for i in issues if i.severity in ("error", "warning"))
        marks_info = analyze_paper_marks(
            qs,
            total_marks=p.total_marks,
            raw_text=raw_text,
            instructions=p.instructions,
        )
        _PAPER_AUDIT_CACHE[p.id] = (stamp, q_count, actionable_count, issues, marks_info)
        _PAPER_AUDIT_CACHE.move_to_end(p.id)
        while len(_PAPER_AUDIT_CACHE) > _PAPER_AUDIT_CACHE_MAX:
            _PAPER_AUDIT_CACHE.popitem(last=False)

    try:
        comp_issues = json.loads(p.completeness_issues_json or "[]")
        if not isinstance(comp_issues, list):
            comp_issues = []
    except Exception:
        comp_issues = []
    verified_q_cnt = sum(1 for q in qs if q.review_status == "verified")
    needs_rev_cnt = sum(1 for q in qs if q.review_status == "needs_review")

    return PyqPaperOut(
        id=p.id,
        subject_id=p.subject_id,
        subject_name=sname,
        document_id=p.document_id,
        document_name=dname,
        title=p.title,
        paper_label=paper_labels.get(
            p.id,
            format_paper_label(
                exam_name=p.exam_name,
                exam_year=p.exam_year,
                title=p.title,
                subject_name=sname,
            ),
        ),
        exam_name=p.exam_name,
        exam_year=p.exam_year,
        semester_label=p.semester_label,
        total_marks=p.total_marks,
        duration_minutes=p.duration_minutes,
        instructions=p.instructions,
        status=p.status,
        parser_used=p.parser_used,
        question_count=q_count,
        embedded_count=e_count,
        extracted_marks_sum=marks_sum,
        printed_marks_sum=marks_info.printed_marks_sum,
        attemptable_marks=marks_info.attemptable_marks,
        has_optional_choices=marks_info.has_optional_choices,
        marks_status=marks_info.marks_status,
        choice_summary=marks_info.choice_summary,
        audit_issue_count=actionable_count,
        audit_issues=issues,
        verification_status=p.verification_status or "needs_review",
        completeness_score=p.completeness_score,
        completeness_issues=comp_issues,
        verified_question_count=verified_q_cnt,
        needs_review_count=needs_rev_cnt,
        created_at=p.created_at,
        updated_at=p.updated_at,
    )


def list_papers(db: Session, *, subject_id: str | None = None) -> list[PyqPaperOut]:
    q = db.query(PyqPaper)
    if subject_id:
        q = q.filter(PyqPaper.subject_id == subject_id)
    rows = q.order_by(desc(PyqPaper.exam_year), desc(PyqPaper.created_at)).all()
    if not rows:
        return []

    paper_ids = [p.id for p in rows]
    subject_ids = {p.subject_id for p in rows}
    doc_ids = {p.document_id for p in rows if p.document_id}

    subjects_by_id = {
        s.id: s.name for s in db.query(Subject.id, Subject.name).filter(Subject.id.in_(subject_ids)).all()
    }
    docs_by_id = (
        {
            d.id: d.original_filename
            for d in db.query(Document.id, Document.original_filename).filter(Document.id.in_(doc_ids)).all()
        }
        if doc_ids
        else {}
    )
    qs_by_paper: dict[str, list[PyqQuestion]] = {}
    for rq in (
        db.query(PyqQuestion)
        .filter(PyqQuestion.paper_id.in_(paper_ids))
        .order_by(PyqQuestion.sort_order)
        .all()
    ):
        qs_by_paper.setdefault(rq.paper_id, []).append(rq)

    # Only load DocumentPage text for cache-missed papers (never on every GET /pyq/papers!)
    uncached_doc_ids = {
        p.document_id
        for p in rows
        if p.document_id
        and not (
            (c := _PAPER_AUDIT_CACHE.get(p.id))
            and c[0] == (p.updated_at.isoformat() if p.updated_at else "")
            and c[1] == len(qs_by_paper.get(p.id, []))
        )
    }
    raw_text_by_doc: dict[str, str] = {}
    if uncached_doc_ids:
        pages_by_doc: dict[str, list[str]] = {}
        for pg in (
            db.query(DocumentPage.document_id, DocumentPage.text_content)
            .filter(DocumentPage.document_id.in_(uncached_doc_ids))
            .order_by(DocumentPage.document_id, DocumentPage.page_number)
            .all()
        ):
            if pg[1]:
                pages_by_doc.setdefault(pg[0], []).append(str(pg[1]))
        raw_text_by_doc = {did: "\n\n".join(parts) for did, parts in pages_by_doc.items()}

    topics_by_subject: dict[str, list[SyllabusTopic]] = {}
    for t in db.query(SyllabusTopic).filter(SyllabusTopic.subject_id.in_(subject_ids)).all():
        topics_by_subject.setdefault(t.subject_id, []).append(t)

    paper_labels = build_paper_labels_map(rows, subjects_by_id)
    return [
        _serialize_paper_batched(
            p,
            subjects_by_id=subjects_by_id,
            docs_by_id=docs_by_id,
            paper_labels=paper_labels,
            qs=qs_by_paper.get(p.id, []),
            topics_by_subject=topics_by_subject,
            raw_text_by_doc=raw_text_by_doc,
        )
        for p in rows
    ]


async def delete_paper(
    db: Session,
    paper_id: str,
    *,
    vector_store: QdrantLocalAdapter,
    secret_store: SecretStore,
) -> None:
    paper = db.query(PyqPaper).filter(PyqPaper.id == paper_id).first()
    if not paper:
        raise NotFoundError("PYQ paper", paper_id)
    sid = paper.subject_id
    vector_store.delete_paper_pyq_points(paper_id)
    invalidate_paper_audit_cache(paper_id)
    db.delete(paper)
    db.commit()
    await recluster_subject(db, sid, vector_store=vector_store, secret_store=secret_store)


def _serialize_question(
    q: PyqQuestion,
    papers_by_id: dict[str, PyqPaper],
    subjects_by_id: dict[str, str],
    units_by_id: dict[str, SyllabusUnit],
    topics_by_id: dict[str, SyllabusTopic],
    clusters_by_id: dict[str, PyqCluster],
    attempts_by_qid: dict[str, list[PyqAttempt]],
    paper_labels: dict[str, str] | None = None,
    mappings_by_qid: dict[str, list[PyqQuestionTopic]] | None = None,
) -> PyqQuestionOut:
    p = papers_by_id.get(q.paper_id)
    u = units_by_id.get(q.unit_id) if q.unit_id else None
    t = topics_by_id.get(q.topic_id) if q.topic_id else None
    cl = clusters_by_id.get(q.cluster_id) if q.cluster_id else None
    atts = attempts_by_qid.get(q.id, [])
    lbl = (
        paper_labels.get(q.paper_id)
        if paper_labels
        else (
            format_paper_label(
                exam_name=p.exam_name,
                exam_year=p.exam_year,
                title=p.title,
                subject_name=subjects_by_id.get(q.subject_id),
            )
            if p
            else None
        )
    )
    try:
        f_warns = json.loads(q.field_warnings_json or "[]")
        if not isinstance(f_warns, list):
            f_warns = []
    except Exception:
        f_warns = []
    mapped_out: list[dict] = []
    for m in (mappings_by_qid.get(q.id, []) if mappings_by_qid else []):
        mu = units_by_id.get(m.unit_id) if m.unit_id else None
        mt = topics_by_id.get(m.topic_id) if m.topic_id else None
        mst = topics_by_id.get(m.subtopic_id) if m.subtopic_id else None
        mapped_out.append({
            "id": m.id,
            "unit_id": m.unit_id,
            "unit_label": f"Unit {mu.unit_number}" if mu else None,
            "topic_id": m.topic_id,
            "topic_title": mt.title if mt else None,
            "subtopic_id": m.subtopic_id,
            "subtopic_title": mst.title if mst else None,
            "is_primary": bool(m.is_primary),
            "confidence": round(float(m.confidence or 0.5), 2),
            "mapping_source": m.mapping_source or "auto",
        })
    return PyqQuestionOut(
        id=q.id,
        paper_id=q.paper_id,
        paper_title=p.title if p else None,
        paper_label=lbl,
        exam_name=p.exam_name if p else None,
        exam_year=p.exam_year if p else None,
        document_id=p.document_id if p else None,
        subject_id=q.subject_id,
        subject_name=subjects_by_id.get(q.subject_id),
        unit_id=q.unit_id,
        unit_label=f"Unit {u.unit_number}: {u.title}" if u else None,
        topic_id=q.topic_id,
        topic_title=t.title if t else None,
        cluster_id=q.cluster_id,
        repeat_count=cl.occurrence_count if cl else 1,
        match_type=cl.match_type if cl else None,
        question_number=q.question_number,
        sub_label=q.sub_label,
        section=q.section,
        page_number=q.page_number,
        question_text=q.question_text,
        marks=q.marks,
        question_type=q.question_type,
        difficulty=q.difficulty,
        cognitive_level=q.cognitive_level,
        origin=q.origin,
        solution_notes=q.solution_notes,
        is_flagged_revision=bool(q.is_flagged_revision),
        is_embedded=bool(q.is_embedded),
        missed_count=int(q.missed_count or 0),
        attempt_count=len(atts),
        last_rating=atts[0].self_rating if atts else None,
        review_status=q.review_status or "needs_review",
        extraction_confidence=round(float(q.extraction_confidence), 2) if q.extraction_confidence is not None else None,
        field_warnings=f_warns,
        mapped_topics=mapped_out,
        created_at=q.created_at,
    )


def list_questions(
    db: Session,
    *,
    subject_id: str | None = None,
    paper_id: str | None = None,
    unit_id: str | None = None,
    topic_id: str | None = None,
    exam_year: int | None = None,
    question_type: str | None = None,
    min_marks: float | None = None,
    max_marks: float | None = None,
    repeats_only: bool = False,
    flagged_only: bool = False,
    search: str | None = None,
) -> list[PyqQuestionOut]:
    q = db.query(PyqQuestion)
    if subject_id:
        q = q.filter(PyqQuestion.subject_id == subject_id)
    if paper_id:
        q = q.filter(PyqQuestion.paper_id == paper_id)
    if unit_id:
        q = q.filter(PyqQuestion.unit_id == unit_id)
    if topic_id:
        q = q.filter(PyqQuestion.topic_id == topic_id)
    if question_type and question_type != "all":
        q = q.filter(PyqQuestion.question_type == question_type)
    if min_marks is not None:
        q = q.filter(PyqQuestion.marks >= min_marks)
    if max_marks is not None:
        q = q.filter(PyqQuestion.marks <= max_marks)
    if repeats_only:
        q = q.filter(PyqQuestion.cluster_id.isnot(None))
    if flagged_only:
        q = q.filter(PyqQuestion.is_flagged_revision.is_(True))

    rows = q.order_by(desc(PyqQuestion.created_at), PyqQuestion.sort_order).all()
    papers_by_id = {p.id: p for p in db.query(PyqPaper).all()}
    if exam_year is not None:
        rows = [r for r in rows if papers_by_id.get(r.paper_id) and papers_by_id[r.paper_id].exam_year == exam_year]
    if search and search.strip():
        needle = search.strip().lower()
        rows = [
            r for r in rows
            if needle in r.question_text.lower() or needle in r.question_number.lower()
        ]

    subjects_by_id = {s.id: s.name for s in db.query(Subject.id, Subject.name).all()}
    paper_labels = build_paper_labels_map(list(papers_by_id.values()), subjects_by_id)
    units_by_id = {u.id: u for u in db.query(SyllabusUnit).all()}
    topics_by_id = {t.id: t for t in db.query(SyllabusTopic).all()}
    clusters_by_id = {c.id: c for c in db.query(PyqCluster).all()}
    atts_by_qid: dict[str, list[PyqAttempt]] = {}
    mappings_by_qid: dict[str, list[PyqQuestionTopic]] = {}
    if rows:
        qids = [r.id for r in rows]
        for a in (
            db.query(PyqAttempt)
            .filter(PyqAttempt.question_id.in_(qids))
            .order_by(desc(PyqAttempt.attempted_at))
            .all()
        ):
            atts_by_qid.setdefault(a.question_id, []).append(a)
        for m in (
            db.query(PyqQuestionTopic)
            .filter(PyqQuestionTopic.question_id.in_(qids))
            .order_by(desc(PyqQuestionTopic.is_primary))
            .all()
        ):
            mappings_by_qid.setdefault(m.question_id, []).append(m)

    return [
        _serialize_question(
            r,
            papers_by_id,
            subjects_by_id,
            units_by_id,
            topics_by_id,
            clusters_by_id,
            atts_by_qid,
            paper_labels,
            mappings_by_qid,
        )
        for r in rows
    ]


async def update_question(
    db: Session,
    question_id: str,
    payload: PyqQuestionUpdate,
    *,
    vector_store: QdrantLocalAdapter | None = None,
    secret_store: SecretStore | None = None,
) -> PyqQuestionOut:
    row = db.query(PyqQuestion).filter(PyqQuestion.id == question_id).first()
    if not row:
        raise NotFoundError("PYQ question", question_id)
    updates = payload.model_dump(exclude_unset=True)
    text_changed = (
        "question_text" in updates
        and (updates["question_text"] or "").strip() != (row.question_text or "").strip()
    )
    topic_changed = "topic_id" in updates and updates["topic_id"] != row.topic_id
    for k, v in updates.items():
        setattr(row, k, v)
    if text_changed:
        row.is_embedded = False
    sid = row.subject_id
    pid = row.paper_id
    db.commit()
    invalidate_paper_audit_cache(pid)
    if (text_changed or topic_changed) and vector_store is not None and secret_store is not None:
        if text_changed:
            vector_store.delete_pyq_point(question_id)
        await recluster_subject(db, sid, vector_store=vector_store, secret_store=secret_store)
    db.refresh(row)
    papers = {p.id: p for p in db.query(PyqPaper).filter(PyqPaper.id == row.paper_id).all()}
    subjects = {s.id: s.name for s in db.query(Subject.id, Subject.name).filter(Subject.id == row.subject_id).all()}
    units = {u.id: u for u in db.query(SyllabusUnit).filter(SyllabusUnit.subject_id == row.subject_id).all()}
    topics = {t.id: t for t in db.query(SyllabusTopic).filter(SyllabusTopic.subject_id == row.subject_id).all()}
    clusters = {c.id: c for c in db.query(PyqCluster).filter(PyqCluster.subject_id == row.subject_id).all()}
    atts = (
        db.query(PyqAttempt)
        .filter(PyqAttempt.question_id == row.id)
        .order_by(desc(PyqAttempt.attempted_at))
        .all()
    )
    maps = (
        db.query(PyqQuestionTopic)
        .filter(PyqQuestionTopic.question_id == row.id)
        .order_by(desc(PyqQuestionTopic.is_primary))
        .all()
    )
    return _serialize_question(
        row, papers, subjects, units, topics, clusters, {row.id: atts}, mappings_by_qid={row.id: maps}
    )


async def delete_question(
    db: Session,
    question_id: str,
    *,
    vector_store: QdrantLocalAdapter,
    secret_store: SecretStore,
) -> None:
    row = db.query(PyqQuestion).filter(PyqQuestion.id == question_id).first()
    if not row:
        raise NotFoundError("PYQ question", question_id)
    sid = row.subject_id
    pid = row.paper_id
    vector_store.delete_pyq_point(question_id)
    invalidate_paper_audit_cache(pid)
    db.delete(row)
    db.commit()
    await recluster_subject(db, sid, vector_store=vector_store, secret_store=secret_store)


def record_attempt(
    db: Session, question_id: str, payload: PyqAttemptCreate
) -> PyqAttemptOut:
    row = db.query(PyqQuestion).filter(PyqQuestion.id == question_id).first()
    if not row:
        raise NotFoundError("PYQ question", question_id)
    inferred_correct = payload.is_correct
    if inferred_correct is None:
        inferred_correct = payload.self_rating == "got_it"
    att = PyqAttempt(
        question_id=row.id,
        user_answer=payload.user_answer,
        self_rating=payload.self_rating,
        marks_obtained=payload.marks_obtained,
        max_marks=payload.max_marks if payload.max_marks is not None else row.marks,
        time_taken_seconds=payload.time_taken_seconds,
        is_correct=inferred_correct,
        confidence_rating=payload.confidence_rating,
        mistake_category=payload.mistake_category,
    )
    db.add(att)

    gap_created = False
    if payload.self_rating == "missed" or payload.mistake_category == "conceptual":
        if payload.self_rating == "missed":
            row.missed_count = int(row.missed_count or 0) + 1
            row.is_flagged_revision = True
        # Soft link: rating a question "Missed" twice (or conceptual mistake) adds/updates KnowledgeGap
        if row.missed_count >= 2 or payload.mistake_category == "conceptual":
            concept = (
                db.query(SyllabusTopic.title).filter(SyllabusTopic.id == row.topic_id).scalar()
                if row.topic_id
                else row.question_text[:80]
            )
            desc_note = (
                f"Repeated {payload.mistake_category.replace('_', ' ')} mistake in PYQ practice ({row.question_number})."
                if payload.mistake_category
                else f"Missed {row.missed_count}× in PYQ practice ({row.question_number})."
            )
            upsert_knowledge_gap(
                db,
                concept=str(concept),
                subject_id=row.subject_id,
                unit_id=row.unit_id,
                topic_id=row.topic_id,
                gap_type="understanding",
                source="pyq_practice",
                description=desc_note,
                commit=False,
            )
            gap_created = True
    elif payload.self_rating == "got_it" and row.missed_count > 0:
        row.missed_count = max(0, int(row.missed_count) - 1)

    db.commit()
    db.refresh(att)
    return PyqAttemptOut(
        id=att.id,
        question_id=att.question_id,
        user_answer=att.user_answer,
        self_rating=att.self_rating,
        marks_obtained=att.marks_obtained,
        max_marks=att.max_marks,
        time_taken_seconds=att.time_taken_seconds,
        is_correct=att.is_correct,
        confidence_rating=att.confidence_rating,
        mistake_category=att.mistake_category,
        attempted_at=att.attempted_at,
        gap_created=gap_created,
    )


async def recluster_subject(
    db: Session,
    subject_id: str,
    *,
    vector_store: QdrantLocalAdapter,
    secret_store: SecretStore,
) -> dict[str, int]:
    from app.services.pyq.dedup import recompute_duplicate_pairs

    qs = db.query(PyqQuestion).filter(PyqQuestion.subject_id == subject_id).all()
    vec_map, emb_model = await embed_pyq_questions(
        db, qs, vector_store=vector_store, secret_store=secret_store
    )
    count = recompute_subject_clusters(
        db, subject_id=subject_id, vectors_by_qid=vec_map, embedding_model=emb_model
    )
    dups = recompute_duplicate_pairs(
        db, subject_id=subject_id, vectors_by_qid=vec_map, embedding_model=emb_model
    )
    return {"questions_embedded": len(vec_map), "clusters_found": count, "duplicates_found": dups}


async def retrieve_pyq_context_for_chat(
    db: Session,
    *,
    vector_store: QdrantLocalAdapter,
    secret_store: SecretStore,
    query: str,
    subject_id: str | None = None,
    unit_id: str | None = None,
    top_k: int = 3,
    fastembed_cache_dir: Any = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Pulls relevant PYQ embeddings into AI Chat ONLY when `pyq_intelligence` module is active."""
    if not is_pyq_module_enabled(db):
        return "", []
    if not query or not query.strip():
        return "", []

    q_exists = db.query(PyqQuestion.id).filter(PyqQuestion.is_embedded.is_(True))
    if subject_id:
        q_exists = q_exists.filter(PyqQuestion.subject_id == subject_id)
    if q_exists.first() is None:
        return "", []

    cache_dir = fastembed_cache_dir or get_default_fastembed_cache_dir()
    q_vec: list[float] | None = None
    model_used: str | None = None

    if is_fastembed_model_cached(cache_dir):
        try:
            emb = await asyncio.to_thread(
                embed_texts_local,
                [query],
                model=DEFAULT_LOCAL_EMBEDDING_MODEL,
                cache_dir=cache_dir,
                input_type="query",
            )
            if emb.vectors:
                q_vec = emb.vectors[0]
                model_used = emb.model
        except Exception:
            pass

    if q_vec is None:
        emb_p = (
            db.query(AIProviderConfig)
            .filter(
                AIProviderConfig.is_default_embedding.is_(True),
                AIProviderConfig.is_enabled.is_(True),
                AIProviderConfig.embedding_model.isnot(None),
            )
            .first()
        )
        if emb_p and emb_p.embedding_model:
            try:
                api_key = secret_store.decrypt(emb_p.encrypted_api_key)
                emb = await embed_texts(
                    base_url=emb_p.base_url,
                    api_key=api_key,
                    model=emb_p.embedding_model,
                    texts=[query],
                    timeout_seconds=min(emb_p.timeout_seconds, 20),
                )
                if emb.vectors:
                    q_vec = emb.vectors[0]
                    model_used = emb.model
            except Exception:
                pass

    if not q_vec:
        return "", []

    hits = vector_store.search_pyq(
        query_vector=q_vec,
        limit=top_k + 2,
        subject_id=subject_id,
        unit_id=None,  # allow matching any PYQ in the subject for exam insight
        embedding_model=model_used,
    )
    if not hits:
        return "", []

    # Calibrated threshold (E5-small clusters tightly around 0.78–0.82 for unrelated text)
    floor = 0.83 if (model_used and "e5" in model_used.lower()) else 0.30
    strong_hits = [h for h in hits if h["score"] >= floor][:top_k]
    if not strong_hits:
        return "", []

    q_ids = [h["question_id"] for h in strong_hits]
    rows = {r.id: r for r in db.query(PyqQuestion).filter(PyqQuestion.id.in_(q_ids)).all()}
    paper_ids = {r.paper_id for r in rows.values()}
    papers = {p.id: p for p in db.query(PyqPaper).filter(PyqPaper.id.in_(paper_ids)).all()}
    cluster_ids = {r.cluster_id for r in rows.values() if r.cluster_id}
    clusters = {
        c.id: c for c in db.query(PyqCluster).filter(PyqCluster.id.in_(cluster_ids)).all()
    } if cluster_ids else {}

    lines: list[str] = []
    meta_items: list[dict[str, Any]] = []
    for h in strong_hits:
        rq = rows.get(h["question_id"])
        if not rq:
            continue
        p = papers.get(rq.paper_id)
        p_lbl = (
            format_paper_label(exam_name=p.exam_name, exam_year=p.exam_year, title=p.title)
            if p
            else ""
        )
        p_prefix = f"{p_lbl} " if p_lbl else ""
        mk = f" · {int(rq.marks)}M" if rq.marks else ""
        rep = clusters[rq.cluster_id].occurrence_count if (rq.cluster_id and rq.cluster_id in clusters) else 1
        rep_tag = f" · repeated x{rep}" if rep > 1 else ""
        sub = f"{rq.sub_label}" if rq.sub_label else ""
        tag = f"[PYQ {p_prefix}{rq.question_number}{sub}{mk}{rep_tag}]"
        lines.append(f"{tag} {rq.question_text.strip()[:300]}")
        meta_items.append({"question_id": rq.id, "tag": tag, "score": round(h["score"], 4)})

    return "\n".join(lines), meta_items
