"""Engine 1: Extraction verification, per-field confidence scoring & paper completeness auditor.

Works alongside ScoreOS's existing document_pages (0× duplicate Vision) and question parser:
- Computes honest per-field confidence (`question_text`, `marks`, `question_number`, `page_number`, `overall`)
- Detects field warnings (`missing_marks`, `short_text`, `missing_page`, `unbalanced_math`, `possible_orphan`)
- Computes paper-level completeness score & verification status (`needs_review | verified | incomplete | flagged`)
- Provides side-by-side Review Queue serialization & explicit user verification updates
"""
from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.academic import Subject, SyllabusTopic, SyllabusUnit
from app.models.document import Document, DocumentPage
from app.models.pyq import PyqPaper, PyqQuestion, PyqQuestionTopic
from app.schemas.pyq_intelligence import (
    PyqPaperVerificationOut,
    PyqReviewQueueItem,
    PyqReviewUpdateRequest,
    PyqTopicMappingOut,
)
from app.services.pyq_validator import (
    _has_unbalanced_math,
    _looks_like_orphan,
    build_paper_labels_map,
)


def compute_question_field_confidence(
    *,
    question_text: str,
    marks: float | None,
    question_number: str,
    page_number: int | None,
    exam_year: int | None,
) -> tuple[dict[str, float], list[str]]:
    """Deterministic per-field confidence & review warnings — zero LLM calls."""
    warnings: list[str] = []
    txt = (question_text or "").strip()

    # question_text confidence
    c_text = 0.92
    if len(txt) < 12:
        c_text = 0.35
        warnings.append("very_short_text")
    elif len(txt) < 25:
        c_text = 0.62
        warnings.append("short_text")
    if _looks_like_orphan(txt):
        c_text = min(c_text, 0.5)
        warnings.append("possible_orphan_subpart")
    if _has_unbalanced_math(txt):
        c_text = min(c_text, 0.58)
        warnings.append("unbalanced_math")

    # marks confidence
    if marks is None:
        c_marks = 0.25
        warnings.append("missing_marks")
    elif marks <= 0 or marks > 100:
        c_marks = 0.3
        warnings.append("unusual_marks")
    else:
        c_marks = 0.9

    # question_number confidence
    if re.match(r"^Q?\d{1,2}$", (question_number or "").strip(), re.IGNORECASE):
        c_qnum = 0.95
    else:
        c_qnum = 0.6
        warnings.append("unusual_question_number")

    # page_number confidence
    if page_number is not None and page_number >= 1:
        c_page = 0.95
    else:
        c_page = 0.45
        warnings.append("missing_page_number")

    if exam_year is None:
        warnings.append("missing_exam_year")

    overall = round(c_text * 0.42 + c_marks * 0.28 + c_qnum * 0.15 + c_page * 0.15, 2)
    return (
        {
            "question_text": round(c_text, 2),
            "marks": round(c_marks, 2),
            "question_number": round(c_qnum, 2),
            "page_number": round(c_page, 2),
            "overall": overall,
        },
        warnings,
    )


def populate_question_verification_metadata(db: Session, paper: PyqPaper) -> None:
    """Computes raw excerpt, field confidence & warnings on newly extracted questions without overwriting verified ones."""
    pages_by_num: dict[int, str] = {}
    if paper.document_id:
        for pg in (
            db.query(DocumentPage.page_number, DocumentPage.text_content)
            .filter(DocumentPage.document_id == paper.document_id)
            .all()
        ):
            pages_by_num[int(pg[0])] = pg[1] or ""

    qs = db.query(PyqQuestion).filter(PyqQuestion.paper_id == paper.id).all()
    for q in qs:
        conf, warns = compute_question_field_confidence(
            question_text=q.question_text,
            marks=q.marks,
            question_number=q.question_number,
            page_number=q.page_number,
            exam_year=paper.exam_year,
        )
        q.field_confidence_json = json.dumps(conf)
        q.field_warnings_json = json.dumps(warns)
        q.extraction_confidence = conf["overall"]
        if not q.raw_excerpt and q.page_number and q.page_number in pages_by_num:
            raw_pg = pages_by_num[q.page_number]
            q.raw_excerpt = raw_pg[:1200] if raw_pg else None
    db.flush()


def evaluate_paper_completeness(db: Session, paper: PyqPaper) -> PyqPaperVerificationOut:
    """Deterministic paper-level completeness & verification audit."""
    qs = (
        db.query(PyqQuestion)
        .filter(PyqQuestion.paper_id == paper.id)
        .order_by(PyqQuestion.sort_order)
        .all()
    )
    active_qs = [q for q in qs if q.review_status != "rejected"]
    total_q = len(active_qs)
    verified_q = sum(1 for q in active_qs if q.review_status == "verified")
    needs_rev_q = sum(1 for q in active_qs if q.review_status == "needs_review")
    flagged_q = sum(1 for q in active_qs if q.review_status == "flagged")
    marks_sum = round(sum(float(q.marks or 0.0) for q in active_qs), 1)

    issues: list[str] = []
    score = 100

    if total_q == 0:
        issues.append("No extracted questions in this paper.")
        score = 0
    if paper.exam_year is None:
        issues.append("Exam year is missing (required for trend analysis).")
        score -= 12
    if paper.exam_name is None or not str(paper.exam_name).strip():
        issues.append("Exam type (e.g. Mid Sem / End Sem) is missing.")
        score -= 6

    missing_marks = sum(1 for q in active_qs if q.marks is None)
    if missing_marks > 0:
        issues.append(f"{missing_marks} question(s) are missing marks.")
        score -= min(25, missing_marks * 5)

    missing_pages = sum(1 for q in active_qs if q.page_number is None)
    if paper.document_id and missing_pages > 0:
        issues.append(f"{missing_pages} question(s) are missing source page numbers.")
        score -= min(15, missing_pages * 3)

    # Check if paper source document has pages with zero extracted questions (possible skipped page!)
    raw_doc_text = ""
    if paper.document_id and total_q > 0:
        doc_pages = (
            db.query(DocumentPage.page_number, DocumentPage.text_content)
            .filter(DocumentPage.document_id == paper.document_id)
            .order_by(DocumentPage.page_number)
            .all()
        )
        raw_doc_text = "\n\n".join(str(p[1] or "") for p in doc_pages if p[1])
        q_pages = {q.page_number for q in active_qs if q.page_number is not None}
        if doc_pages and q_pages:
            content_pages = {int(p[0]) for p in doc_pages if len((p[1] or "").strip()) >= 120}
            skipped = sorted(content_pages - q_pages)
            # Only flag skipped pages when there are multiple content pages and at least one is missing
            if skipped and len(skipped) < len(content_pages):
                issues.append(f"Source page(s) {skipped} have text but no linked questions (check if skipped).")
                score -= min(20, len(skipped) * 8)

    from app.services.pyq.choice_rules import analyze_paper_marks

    marks_info = analyze_paper_marks(
        active_qs,
        total_marks=paper.total_marks,
        raw_text=raw_doc_text,
        instructions=paper.instructions,
    )
    if not paper.instructions and marks_info.detected_instructions:
        paper.instructions = marks_info.detected_instructions

    if marks_info.marks_status == "incomplete":
        issues.append(marks_info.choice_summary or f"Extracted marks ({marks_sum:g}M) fall short of paper total ({paper.total_marks:g}M).")
        score -= 22
    elif marks_info.marks_status == "mismatch":
        issues.append(marks_info.choice_summary or f"Extracted marks ({marks_sum:g}M) exceed paper total ({paper.total_marks:g}M) — check for duplicated parent marks.")
        score -= 18

    score = max(0, min(100, score))

    if total_q == 0 or (paper.total_marks and marks_sum < paper.total_marks * 0.72):
        v_status = "incomplete"
    elif flagged_q > 0:
        v_status = "flagged"
    elif verified_q == total_q and total_q > 0:
        v_status = "verified"
    else:
        v_status = "needs_review"

    paper.completeness_score = score
    paper.completeness_issues_json = json.dumps(issues)
    paper.verification_status = v_status
    db.flush()

    sname = db.query(Subject.name).filter(Subject.id == paper.subject_id).scalar()
    all_subj_papers = db.query(PyqPaper).filter(PyqPaper.subject_id == paper.subject_id).all()
    labels = build_paper_labels_map(all_subj_papers, {paper.subject_id: str(sname)} if sname else None)

    return PyqPaperVerificationOut(
        paper_id=paper.id,
        paper_label=labels.get(paper.id, paper.title),
        verification_status=v_status,  # type: ignore[arg-type]
        completeness_score=score,
        total_questions=total_q,
        verified_questions=verified_q,
        needs_review_questions=needs_rev_q,
        flagged_questions=flagged_q,
        extracted_marks_sum=marks_sum,
        total_marks=paper.total_marks,
        issues=issues,
    )


def verify_entire_paper(db: Session, paper_id: str) -> PyqPaperVerificationOut:
    """Marks all non-rejected questions in a paper as verified and updates paper status."""
    paper = db.query(PyqPaper).filter(PyqPaper.id == paper_id).first()
    if not paper:
        raise NotFoundError("PYQ paper", paper_id)
    db.query(PyqQuestion).filter(
        PyqQuestion.paper_id == paper_id,
        PyqQuestion.review_status != "rejected",
    ).update({"review_status": "verified", "verified": True}, synchronize_session=False)
    db.commit()
    res = evaluate_paper_completeness(db, paper)
    db.commit()
    return res


def get_review_queue(
    db: Session,
    *,
    subject_id: str | None = None,
    paper_id: str | None = None,
    status_filter: str | None = "needs_review",
) -> list[PyqReviewQueueItem]:
    q = db.query(PyqQuestion)
    if subject_id:
        q = q.filter(PyqQuestion.subject_id == subject_id)
    if paper_id:
        q = q.filter(PyqQuestion.paper_id == paper_id)
    if status_filter == "issues_only":
        def _safe_warnings(raw: str | None) -> list[str]:
            if not raw:
                return []
            try:
                parsed = json.loads(raw)
                return parsed if isinstance(parsed, list) else []
            except (ValueError, TypeError):
                return []

        rows = [
            r
            for r in q.order_by(PyqQuestion.paper_id, PyqQuestion.page_number, PyqQuestion.sort_order).all()
            if r.review_status == "flagged"
            or any(
                w in ("missing_marks", "unbalanced_math", "very_short_text", "possible_orphan_subpart")
                for w in _safe_warnings(r.field_warnings_json)
            )
        ]
    else:
        if status_filter and status_filter != "all":
            q = q.filter(PyqQuestion.review_status == status_filter)
        rows = q.order_by(PyqQuestion.paper_id, PyqQuestion.page_number, PyqQuestion.sort_order).all()
    if not rows:
        return []

    pids = {r.paper_id for r in rows}
    sids = {r.subject_id for r in rows}
    papers = db.query(PyqPaper).filter(PyqPaper.id.in_(pids)).all()
    papers_by_id = {p.id: p for p in papers}
    all_subj_papers = db.query(PyqPaper).filter(PyqPaper.subject_id.in_(sids)).all()
    subjects_by_id = {s.id: s.name for s in db.query(Subject.id, Subject.name).filter(Subject.id.in_(sids)).all()}
    labels = build_paper_labels_map(all_subj_papers, subjects_by_id)

    doc_ids = {p.document_id for p in papers if p.document_id}
    docs_by_id = (
        {d.id: d.original_filename for d in db.query(Document.id, Document.original_filename).filter(Document.id.in_(doc_ids)).all()}
        if doc_ids
        else {}
    )
    units_by_id = {u.id: u for u in db.query(SyllabusUnit).filter(SyllabusUnit.subject_id.in_(sids)).all()}
    topics_by_id = {t.id: t for t in db.query(SyllabusTopic).filter(SyllabusTopic.subject_id.in_(sids)).all()}

    qids = [r.id for r in rows]
    maps_by_qid: dict[str, list[PyqTopicMappingOut]] = {}
    for m in (
        db.query(PyqQuestionTopic)
        .filter(PyqQuestionTopic.question_id.in_(qids))
        .order_by(desc(PyqQuestionTopic.is_primary))
        .all()
    ):
        u = units_by_id.get(m.unit_id) if m.unit_id else None
        t = topics_by_id.get(m.topic_id) if m.topic_id else None
        st = topics_by_id.get(m.subtopic_id) if m.subtopic_id else None
        maps_by_qid.setdefault(m.question_id, []).append(
            PyqTopicMappingOut(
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
        )

    items: list[PyqReviewQueueItem] = []
    for r in rows:
        p = papers_by_id.get(r.paper_id)
        try:
            fconf = json.loads(r.field_confidence_json or "{}")
        except Exception:
            fconf = {}
        try:
            fwarns = json.loads(r.field_warnings_json or "[]")
        except Exception:
            fwarns = []
        preview_url = (
            f"/api/v1/documents/{p.document_id}/pages/{r.page_number}/preview"
            if (p and p.document_id and r.page_number)
            else None
        )
        items.append(
            PyqReviewQueueItem(
                id=r.id,
                paper_id=r.paper_id,
                paper_label=labels.get(r.paper_id, p.title if p else "PYQ"),
                document_id=p.document_id if p else None,
                document_name=docs_by_id.get(p.document_id) if (p and p.document_id) else None,
                exam_year=p.exam_year if p else None,
                question_number=r.question_number,
                sub_label=r.sub_label,
                section=r.section,
                page_number=r.page_number,
                preview_url=preview_url,
                question_text=r.question_text,
                raw_excerpt=r.raw_excerpt,
                marks=r.marks,
                question_type=r.question_type,
                difficulty=r.difficulty,
                cognitive_level=r.cognitive_level,
                review_status=r.review_status if r.review_status in ("needs_review", "verified", "flagged", "rejected") else "needs_review",  # type: ignore[arg-type]
                extraction_confidence=round(float(r.extraction_confidence or fconf.get("overall") or 0.75), 2),
                field_confidence=fconf if isinstance(fconf, dict) else {},
                field_warnings=fwarns if isinstance(fwarns, list) else [],
                unit_id=r.unit_id,
                topic_id=r.topic_id,
                mapped_topics=maps_by_qid.get(r.id, []),
            )
        )
    return items


def apply_question_review(
    db: Session,
    question_id: str,
    payload: PyqReviewUpdateRequest,
) -> dict[str, Any]:
    q = db.query(PyqQuestion).filter(PyqQuestion.id == question_id).first()
    if not q:
        raise NotFoundError("PYQ question", question_id)
    updates = payload.model_dump(exclude_unset=True)
    for k, v in updates.items():
        if v is not None or k in ("sub_label", "section", "page_number", "marks"):
            setattr(q, k, v)
    q.review_status = payload.review_status
    q.verified = payload.review_status == "verified"

    paper = db.query(PyqPaper).filter(PyqPaper.id == q.paper_id).first()
    conf, warns = compute_question_field_confidence(
        question_text=q.question_text,
        marks=q.marks,
        question_number=q.question_number,
        page_number=q.page_number,
        exam_year=paper.exam_year if paper else None,
    )
    q.field_confidence_json = json.dumps(conf)
    q.field_warnings_json = json.dumps(warns)
    q.extraction_confidence = conf["overall"]
    db.commit()

    paper_status = evaluate_paper_completeness(db, paper) if paper else None
    db.commit()
    return {
        "question_id": q.id,
        "review_status": q.review_status,
        "extraction_confidence": q.extraction_confidence,
        "paper": paper_status.model_dump() if paper_status else None,
    }
