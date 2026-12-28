"""Engine 2: Multi-topic & subtopic syllabus mapping with sacred manual overrides & history.

- Maps each question to 1+ syllabus entries (`unit_id`, `topic_id`, `subtopic_id` via `parent_topic_id`).
- Uses generic normalized IDF token overlap + optional precomputed embeddings (zero hardcoded subjects!).
- NEVER overwrites `mapping_source == 'manual'` rows during re-runs.
- Logs every add, remove, override, or auto-map into `pyq_mapping_history`.
"""
from __future__ import annotations

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.academic import SyllabusTopic, SyllabusUnit
from app.models.pyq import PyqMappingHistory, PyqQuestion, PyqQuestionTopic
from app.schemas.pyq_intelligence import (
    PyqMappingHistoryOut,
    PyqTopicMappingInput,
    PyqTopicMappingOut,
)
from app.services.pyq_validator import match_all_syllabus_topics


def _serialize_mapping(
    m: PyqQuestionTopic,
    units_by_id: dict[str, SyllabusUnit],
    topics_by_id: dict[str, SyllabusTopic],
) -> PyqTopicMappingOut:
    u = units_by_id.get(m.unit_id) if m.unit_id else None
    t = topics_by_id.get(m.topic_id) if m.topic_id else None
    st = topics_by_id.get(m.subtopic_id) if m.subtopic_id else None
    return PyqTopicMappingOut(
        id=m.id,
        question_id=m.question_id,
        unit_id=m.unit_id,
        unit_label=f"Unit {u.unit_number}: {u.title}" if u else None,
        topic_id=m.topic_id,
        topic_title=t.title if t else None,
        subtopic_id=m.subtopic_id,
        subtopic_title=st.title if st else None,
        is_primary=bool(m.is_primary),
        confidence=round(float(m.confidence or 0.5), 2),
        mapping_source=m.mapping_source if m.mapping_source in ("auto", "manual") else "auto",  # type: ignore[arg-type]
    )


def get_question_mappings(db: Session, question_id: str) -> list[PyqTopicMappingOut]:
    q = db.query(PyqQuestion).filter(PyqQuestion.id == question_id).first()
    if not q:
        raise NotFoundError("PYQ question", question_id)
    units_by_id = {u.id: u for u in db.query(SyllabusUnit).filter(SyllabusUnit.subject_id == q.subject_id).all()}
    topics_by_id = {t.id: t for t in db.query(SyllabusTopic).filter(SyllabusTopic.subject_id == q.subject_id).all()}
    rows = (
        db.query(PyqQuestionTopic)
        .filter(PyqQuestionTopic.question_id == question_id)
        .order_by(desc(PyqQuestionTopic.is_primary), PyqQuestionTopic.created_at)
        .all()
    )
    return [_serialize_mapping(m, units_by_id, topics_by_id) for m in rows]


def get_mapping_history(db: Session, question_id: str) -> list[PyqMappingHistoryOut]:
    q = db.query(PyqQuestion).filter(PyqQuestion.id == question_id).first()
    if not q:
        raise NotFoundError("PYQ question", question_id)
    topics_by_id = {t.id: t.title for t in db.query(SyllabusTopic.id, SyllabusTopic.title).filter(SyllabusTopic.subject_id == q.subject_id).all()}
    rows = (
        db.query(PyqMappingHistory)
        .filter(PyqMappingHistory.question_id == question_id)
        .order_by(desc(PyqMappingHistory.created_at))
        .limit(50)
        .all()
    )
    return [
        PyqMappingHistoryOut(
            id=r.id,
            question_id=r.question_id,
            action=r.action,
            unit_id=r.unit_id,
            topic_id=r.topic_id,
            topic_title=topics_by_id.get(r.topic_id) if r.topic_id else None,
            subtopic_id=r.subtopic_id,
            subtopic_title=topics_by_id.get(r.subtopic_id) if r.subtopic_id else None,
            source=r.source,
            note=r.note,
            created_at=r.created_at,
        )
        for r in rows
    ]


def _sync_question_primary_fk(db: Session, q: PyqQuestion) -> None:
    """Keeps legacy `q.unit_id` / `q.topic_id` aligned with the primary mapping row."""
    primary = (
        db.query(PyqQuestionTopic)
        .filter(PyqQuestionTopic.question_id == q.id)
        .order_by(desc(PyqQuestionTopic.is_primary), desc(PyqQuestionTopic.confidence))
        .first()
    )
    if primary:
        q.unit_id = primary.unit_id
        q.topic_id = primary.topic_id
    else:
        q.unit_id = None
        q.topic_id = None


def set_manual_mappings(
    db: Session,
    question_id: str,
    mappings: list[PyqTopicMappingInput],
    *,
    note: str | None = None,
) -> list[PyqTopicMappingOut]:
    """Replaces a question's topic/subtopic assignments as `mapping_source='manual'` and logs history."""
    q = db.query(PyqQuestion).filter(PyqQuestion.id == question_id).first()
    if not q:
        raise NotFoundError("PYQ question", question_id)

    topics_by_id = {
        t.id: t for t in db.query(SyllabusTopic).filter(SyllabusTopic.subject_id == q.subject_id).all()
    }
    units_by_id = {
        u.id: u for u in db.query(SyllabusUnit).filter(SyllabusUnit.subject_id == q.subject_id).all()
    }

    old_rows = db.query(PyqQuestionTopic).filter(PyqQuestionTopic.question_id == question_id).all()
    old_primary_tid = next((r.topic_id for r in old_rows if r.is_primary), q.topic_id)
    for r in old_rows:
        db.add(
            PyqMappingHistory(
                question_id=question_id,
                action="removed",
                unit_id=r.unit_id,
                topic_id=r.topic_id,
                subtopic_id=r.subtopic_id,
                previous_topic_id=old_primary_tid,
                source="manual",
                note=note or "Replaced by manual mapping update",
            )
        )
        db.delete(r)
    db.flush()

    created: list[PyqQuestionTopic] = []
    seen_keys: set[tuple[str | None, str | None, str | None]] = set()
    has_primary = any(m.is_primary for m in mappings)
    for idx, inp in enumerate(mappings):
        uid = inp.unit_id
        tid = inp.topic_id
        stid = inp.subtopic_id

        # Resolve parent topic & unit automatically when subtopic or topic is provided
        if stid and stid in topics_by_id:
            st_obj = topics_by_id[stid]
            uid = uid or st_obj.unit_id
            if st_obj.parent_topic_id and not tid:
                tid = st_obj.parent_topic_id
        if tid and tid in topics_by_id and not uid:
            uid = topics_by_id[tid].unit_id

        key = (uid, tid, stid)
        if key in seen_keys or (uid is None and tid is None and stid is None):
            continue
        seen_keys.add(key)

        is_p = bool(inp.is_primary) or (not has_primary and idx == 0)
        row = PyqQuestionTopic(
            question_id=question_id,
            unit_id=uid,
            topic_id=tid,
            subtopic_id=stid,
            is_primary=is_p,
            confidence=1.0,
            mapping_source="manual",
        )
        db.add(row)
        created.append(row)
        db.add(
            PyqMappingHistory(
                question_id=question_id,
                action="set_primary" if is_p else "added",
                unit_id=uid,
                topic_id=tid,
                subtopic_id=stid,
                previous_topic_id=old_primary_tid,
                source="manual",
                note=note,
            )
        )

    db.flush()
    _sync_question_primary_fk(db, q)
    db.commit()
    return [_serialize_mapping(m, units_by_id, topics_by_id) for m in created]


def auto_map_subject_questions(
    db: Session,
    subject_id: str,
    *,
    paper_id: str | None = None,
    vectors_by_qid: dict[str, list[float]] | None = None,
    topic_vectors: dict[str, list[float]] | None = None,
    max_topics_per_question: int = 3,
    preserve_existing_topic: bool = False,
) -> dict[str, int]:
    """Maps questions to multiple syllabus topics & subtopics while NEVER overwriting manual mappings."""
    qq = db.query(PyqQuestion).filter(PyqQuestion.subject_id == subject_id)
    if paper_id:
        qq = qq.filter(PyqQuestion.paper_id == paper_id)
    questions = qq.all()
    topics = db.query(SyllabusTopic).filter(SyllabusTopic.subject_id == subject_id).all()
    if not questions or not topics:
        return {"mapped_questions": 0, "skipped_manual": 0, "mappings_created": 0}

    qids = [q.id for q in questions]
    existing_by_qid: dict[str, list[PyqQuestionTopic]] = {}
    for row in db.query(PyqQuestionTopic).filter(PyqQuestionTopic.question_id.in_(qids)).all():
        existing_by_qid.setdefault(row.question_id, []).append(row)

    mapped_qs = 0
    skipped_manual = 0
    created_cnt = 0

    for q in questions:
        existing = existing_by_qid.get(q.id, [])
        if any(r.mapping_source == "manual" for r in existing):
            skipped_manual += 1
            continue

        # When committing explicit user/API assignments, honor `q.topic_id` as primary truth
        if preserve_existing_topic and q.topic_id:
            if not existing:
                db.add(
                    PyqQuestionTopic(
                        question_id=q.id,
                        unit_id=q.unit_id,
                        topic_id=q.topic_id,
                        subtopic_id=None,
                        is_primary=True,
                        confidence=0.85,
                        mapping_source="auto",
                    )
                )
                created_cnt += 1
            continue

        q_vec = vectors_by_qid.get(q.id) if vectors_by_qid else None
        hits = match_all_syllabus_topics(
            q.question_text,
            topics,
            max_results=max_topics_per_question,
            question_vector=q_vec,
            topic_vectors=topic_vectors,
        )
        if not hits:
            # Keep existing primary fallback if present so we never destroy a previously linked topic
            if not existing and (q.unit_id or q.topic_id):
                db.add(
                    PyqQuestionTopic(
                        question_id=q.id,
                        unit_id=q.unit_id,
                        topic_id=q.topic_id,
                        subtopic_id=None,
                        is_primary=True,
                        confidence=0.65,
                        mapping_source="auto",
                    )
                )
                created_cnt += 1
            continue

        # Clear only previous AUTO mappings
        for old_r in existing:
            db.delete(old_r)
        db.flush()

        top_score = hits[0][0]
        for idx, (score, t_obj) in enumerate(hits):
            # Keep secondary topics only when genuinely strong relative to primary (>= 55% or exact match)
            if idx > 0 and score < max(3.2, top_score * 0.55):
                continue
            conf = round(min(0.98, max(0.35, score / 8.5)), 2)
            is_subtopic = t_obj.parent_topic_id is not None
            tid = t_obj.parent_topic_id if is_subtopic else t_obj.id
            stid = t_obj.id if is_subtopic else None
            db.add(
                PyqQuestionTopic(
                    question_id=q.id,
                    unit_id=t_obj.unit_id,
                    topic_id=tid,
                    subtopic_id=stid,
                    is_primary=(idx == 0),
                    confidence=conf,
                    mapping_source="auto",
                )
            )
            db.add(
                PyqMappingHistory(
                    question_id=q.id,
                    action="auto_mapped",
                    unit_id=t_obj.unit_id,
                    topic_id=tid,
                    subtopic_id=stid,
                    previous_topic_id=q.topic_id,
                    source="auto",
                    note=f"Score {score:.2f} (confidence {conf:.2f})",
                )
            )
            created_cnt += 1
        db.flush()
        _sync_question_primary_fk(db, q)
        mapped_qs += 1

    db.commit()
    return {
        "mapped_questions": mapped_qs,
        "skipped_manual": skipped_manual,
        "mappings_created": created_cnt,
    }
