"""Engine 4: Deterministic Frequency Analytics & 3-Way Syllabus Coverage Intelligence.

Zero LLM calls. Compares THREE independent sources of truth:
  1. Official Syllabus (`syllabus_units` + `syllabus_topics`, including subtopics via `parent_topic_id`)
  2. Available PYQs (via `pyq_question_topics` multi-topic mappings, respecting `verified_only`!)
  3. Uploaded Study Resources (`document_chunks` excluding `category in ('pyq', 'syllabus')`)

Never double-counts marks at paper level; explicitly labels attributed topic marks.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from sqlalchemy.orm import Session

from app.models.academic import Subject, SyllabusTopic, SyllabusUnit
from app.models.document import Document, DocumentChunk
from app.models.pyq import PyqPaper, PyqQuestion, PyqQuestionTopic
from app.schemas.pyq_intelligence import (
    PyqCoverageItem,
    PyqMarksBucketOut,
    PyqUnitCoverageOut,
)
from app.services.pyq_validator import _tokenize_topic


def compute_marks_buckets(questions: list[PyqQuestion]) -> list[PyqMarksBucketOut]:
    buckets: dict[str, dict[str, float]] = {
        "1–2M": {"count": 0, "marks": 0.0},
        "3–5M": {"count": 0, "marks": 0.0},
        "6–10M": {"count": 0, "marks": 0.0},
        "10+M": {"count": 0, "marks": 0.0},
        "Unmarked": {"count": 0, "marks": 0.0},
    }
    for q in questions:
        m = q.marks
        if m is None:
            b = "Unmarked"
        elif m <= 2:
            b = "1–2M"
        elif m <= 5:
            b = "3–5M"
        elif m <= 10:
            b = "6–10M"
        else:
            b = "10+M"
        buckets[b]["count"] += 1
        buckets[b]["marks"] += float(m or 0.0)
    return [
        PyqMarksBucketOut(label=k, count=int(v["count"]), total_marks=round(v["marks"], 1))
        for k, v in buckets.items()
        if v["count"] > 0 or k in ("1–2M", "3–5M", "6–10M")
    ]


def load_question_topic_map(
    db: Session, questions: list[PyqQuestion]
) -> dict[str, list[PyqQuestionTopic]]:
    """Loads multi-topic rows for questions, synthesizing fallback from `q.topic_id` only if join table empty."""
    if not questions:
        return {}
    qids = [q.id for q in questions]
    by_qid: dict[str, list[PyqQuestionTopic]] = defaultdict(list)
    for row in db.query(PyqQuestionTopic).filter(PyqQuestionTopic.question_id.in_(qids)).all():
        by_qid[row.question_id].append(row)
    return by_qid


def compute_three_way_coverage(
    db: Session,
    *,
    subject_id: str | None = None,
    verified_only: bool = False,
) -> tuple[dict[str, int], list[PyqUnitCoverageOut]]:
    """Compares Official Syllabus vs. Available PYQs vs. Uploaded Study Resources."""
    uq = db.query(SyllabusUnit)
    tq = db.query(SyllabusTopic)
    qq = db.query(PyqQuestion).filter(PyqQuestion.review_status != "rejected")
    if subject_id:
        uq = uq.filter(SyllabusUnit.subject_id == subject_id)
        tq = tq.filter(SyllabusTopic.subject_id == subject_id)
        qq = qq.filter(PyqQuestion.subject_id == subject_id)
    if verified_only:
        qq = qq.filter(PyqQuestion.review_status == "verified")

    units = uq.order_by(SyllabusUnit.unit_number).all()
    topics = tq.order_by(SyllabusTopic.sort_order).all()
    questions = qq.all()

    if not units or not topics:
        return (
            {
                "syllabus_topics": len(topics),
                "in_pyq": 0,
                "in_resources": 0,
                "tested_and_covered": 0,
                "tested_missing_resources": 0,
                "covered_untested": 0,
                "missing_both": len(topics),
            },
            [],
        )

    units_by_id = {u.id: u for u in units}
    q_by_id = {q.id: q for q in questions}
    qt_map = load_question_topic_map(db, questions)

    # Count PYQ appearances & attributed marks per topic (and roll subtopic up to parent topic too!)
    pyq_counts: dict[str, set[str]] = defaultdict(set)
    pyq_marks: dict[str, float] = defaultdict(float)
    topic_parent = {t.id: t.parent_topic_id for t in topics}

    for q in questions:
        m_rows = qt_map.get(q.id, [])
        tids_hit: set[str] = set()
        if m_rows:
            for r in m_rows:
                if r.subtopic_id:
                    tids_hit.add(r.subtopic_id)
                if r.topic_id:
                    tids_hit.add(r.topic_id)
        elif q.topic_id:
            tids_hit.add(q.topic_id)
        # Roll subtopic up to parent topic if mapped only at subtopic level
        for tid in list(tids_hit):
            par = topic_parent.get(tid)
            if par:
                tids_hit.add(par)
        for tid in tids_hit:
            if q.id not in pyq_counts[tid]:
                pyq_counts[tid].add(q.id)
                pyq_marks[tid] += float(q.marks or 0.0)

    # Count uploaded study-resource chunks (EXCLUDE pyq and syllabus documents!)
    cq = (
        db.query(DocumentChunk.topic_id, DocumentChunk.unit_id, DocumentChunk.content)
        .join(Document, Document.id == DocumentChunk.document_id)
        .filter(~Document.category.in_(["pyq", "syllabus"]))
    )
    if subject_id:
        cq = cq.filter(DocumentChunk.subject_id == subject_id)
    chunk_rows = cq.all()

    res_chunks_by_topic: dict[str, int] = defaultdict(int)
    chunk_texts_by_unit: dict[str | None, list[str]] = defaultdict(list)
    for c_tid, c_uid, c_text in chunk_rows:
        if c_tid:
            res_chunks_by_topic[c_tid] += 1
        if c_text:
            chunk_texts_by_unit[c_uid].append((c_text or "").lower())

    all_chunk_low = [t for lst in chunk_texts_by_unit.values() for t in lst]

    summary = {
        "syllabus_topics": 0,
        "in_pyq": 0,
        "in_resources": 0,
        "tested_and_covered": 0,
        "tested_missing_resources": 0,
        "covered_untested": 0,
        "missing_both": 0,
    }
    unit_outs: list[PyqUnitCoverageOut] = []
    topics_by_unit: dict[str, list[SyllabusTopic]] = defaultdict(list)
    for t in topics:
        topics_by_unit[t.unit_id].append(t)

    for u in units:
        u_topics = topics_by_unit.get(u.id, [])
        u_label = f"Unit {u.unit_number}: {u.title}"
        # Prefer unit-scoped resource chunks if any are tagged to this unit, plus untagged subject chunks
        unit_texts = chunk_texts_by_unit.get(u.id, []) + chunk_texts_by_unit.get(None, [])
        search_pool = unit_texts if unit_texts else all_chunk_low

        missing_res: list[PyqCoverageItem] = []
        in_res_untested: list[PyqCoverageItem] = []
        tested_cov: list[PyqCoverageItem] = []
        missing_both: list[PyqCoverageItem] = []

        for t in u_topics:
            summary["syllabus_topics"] += 1
            apps = len(pyq_counts.get(t.id, set()))
            mks = round(pyq_marks.get(t.id, 0.0), 1)
            in_pyq = apps > 0

            # Resource coverage: explicit topic_id link OR strong lexical overlap in uploaded notes
            r_cnt = res_chunks_by_topic.get(t.id, 0)
            if r_cnt == 0 and search_pool:
                t_toks = _tokenize_topic(t.title)
                if t_toks:
                    needed = max(1, min(2, len(t_toks)))
                    for txt in search_pool:
                        hits = sum(1 for w in t_toks if w in txt)
                        if hits >= needed:
                            r_cnt += 1
            in_res = r_cnt > 0

            if in_pyq:
                summary["in_pyq"] += 1
            if in_res:
                summary["in_resources"] += 1

            if in_pyq and in_res:
                bucket = "tested_and_covered"
            elif in_pyq and not in_res:
                bucket = "tested_missing_resources"
            elif not in_pyq and in_res:
                bucket = "covered_untested"
            else:
                bucket = "missing_both"
            summary[bucket] += 1

            item = PyqCoverageItem(
                topic_id=t.id,
                topic_title=t.title,
                unit_id=u.id,
                unit_label=u_label,
                parent_topic_id=t.parent_topic_id,
                in_pyq=in_pyq,
                in_resources=in_res,
                pyq_appearances=apps,
                pyq_marks_total=mks,
                resource_chunks=r_cnt,
                bucket=bucket,  # type: ignore[arg-type]
            )
            if bucket == "tested_and_covered":
                tested_cov.append(item)
            elif bucket == "tested_missing_resources":
                missing_res.append(item)
            elif bucket == "covered_untested":
                in_res_untested.append(item)
            else:
                missing_both.append(item)

        unit_outs.append(
            PyqUnitCoverageOut(
                unit_id=u.id,
                unit_label=u_label,
                syllabus_topics=len(u_topics),
                pyq_topics=sum(1 for t in u_topics if len(pyq_counts.get(t.id, set())) > 0),
                resource_topics=len(tested_cov) + len(in_res_untested),
                missing_in_resources=missing_res,
                in_resources_untested=in_res_untested,
                tested_and_covered=tested_cov,
                missing_both=missing_both,
            )
        )

    return summary, unit_outs
