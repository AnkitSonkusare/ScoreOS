"""Engine 3: Pure Duplicate Detection (strictly separate from topic/pattern trends).

Identifies genuine cross-paper duplicate questions (`exact`, `near_duplicate`, `conceptual`)
and stores explainable pairwise evidence (`lexical_score`, `semantic_score`, `combined_score`,
`shared_terms`) in `pyq_duplicate_pairs`.
- NEVER links two questions from the same paper (`paper_id != paper_id`).
- Uses dynamic per-subject corpus DF filtering (zero hardcoded subject terms!).
- Guards against explicit universal antonym polarity flips.
"""
from __future__ import annotations

import json
import math

from sqlalchemy.orm import Session

from app.models.academic import Subject
from app.models.pyq import PyqDuplicatePair, PyqPaper, PyqQuestion
from app.schemas.pyq_intelligence import PyqDuplicatePairOut, PyqDuplicateQuestionRef
from app.services.pyq_clustering_service import (
    _cosine,
    _domain_tokens,
    _has_concept_conflict,
    _jaccard,
    _normalize_exact,
)
from app.services.pyq_validator import build_paper_labels_map


def recompute_duplicate_pairs(
    db: Session,
    subject_id: str,
    *,
    vectors_by_qid: dict[str, list[float]] | None = None,
    embedding_model: str | None = None,
) -> int:
    """Rebuilds explainable pairwise duplicate records strictly across distinct papers."""
    db.query(PyqDuplicatePair).filter(PyqDuplicatePair.subject_id == subject_id).delete()
    db.flush()

    questions = (
        db.query(PyqQuestion)
        .filter(PyqQuestion.subject_id == subject_id, PyqQuestion.review_status != "rejected")
        .order_by(PyqQuestion.created_at, PyqQuestion.sort_order)
        .all()
    )
    distinct_papers = {q.paper_id for q in questions}
    if len(questions) < 2 or len(distinct_papers) < 2:
        db.commit()
        return 0

    n = len(questions)
    raw_texts = [q.question_text or "" for q in questions]
    norm_texts = [_normalize_exact(t) for t in raw_texts]
    raw_tokens = [_domain_tokens(t) for t in raw_texts]

    # Dynamic per-subject corpus DF filter so ubiquitous words never create false duplicates
    if n >= 6:
        df_counts: dict[str, int] = {}
        for ts in raw_tokens:
            for tok in ts:
                df_counts[tok] = df_counts.get(tok, 0) + 1
        ubiq = {tok for tok, cnt in df_counts.items() if (cnt / n) > 0.55}
        dom_tokens = [(ts - ubiq) or ts for ts in raw_tokens]
    else:
        dom_tokens = raw_tokens

    vecs = [vectors_by_qid.get(q.id) if vectors_by_qid else None for q in questions]
    cos_floor = 0.94 if (embedding_model and "e5" in embedding_model.lower()) else 0.86

    created = 0
    for i in range(n):
        for j in range(i + 1, n):
            qa, qb = questions[i], questions[j]
            if qa.paper_id == qb.paper_id:
                continue
            if len(norm_texts[i]) < 16 or len(norm_texts[j]) < 16:
                continue

            match_type: str | None = None
            lex = round(_jaccard(dom_tokens[i], dom_tokens[j]), 4)
            shared = sorted(dom_tokens[i] & dom_tokens[j])
            sem: float | None = None
            vi, vj = vecs[i], vecs[j]
            if vi is not None and vj is not None and len(vi) == len(vj):
                sem = round(_cosine(vi, vj), 4)

            if norm_texts[i] == norm_texts[j]:
                match_type = "exact"
                combined = 1.0
                lex = 1.0
            elif _has_concept_conflict(raw_texts[i], raw_texts[j]):
                continue
            elif len(shared) >= 3 and lex >= 0.58:
                match_type = "near_duplicate"
                combined = round(max(lex, 0.85 + lex * 0.14), 4)
            elif len(dom_tokens[i]) >= 2 and len(dom_tokens[j]) >= 2 and sem is not None:
                if (sem >= cos_floor and len(shared) >= 2 and lex >= 0.28) or (
                    len(shared) >= 4 and lex >= 0.42 and sem >= (cos_floor - 0.03)
                ):
                    match_type = "conceptual"
                    combined = round(sem * 0.65 + lex * 0.35, 4)
                else:
                    continue
            else:
                continue

            db.add(
                PyqDuplicatePair(
                    subject_id=subject_id,
                    question_a_id=qa.id,
                    question_b_id=qb.id,
                    match_type=match_type,
                    lexical_score=lex,
                    semantic_score=sem,
                    combined_score=min(1.0, combined),
                    shared_terms_json=json.dumps(shared[:12]),
                )
            )
            created += 1

    db.commit()
    return created


def list_duplicate_pairs(
    db: Session,
    *,
    subject_id: str | None = None,
    verified_only: bool = False,
) -> list[PyqDuplicatePairOut]:
    pq = db.query(PyqDuplicatePair)
    if subject_id:
        pq = pq.filter(PyqDuplicatePair.subject_id == subject_id)
    pairs = pq.order_by(PyqDuplicatePair.combined_score.desc()).all()
    if not pairs:
        return []

    qids = {p.question_a_id for p in pairs} | {p.question_b_id for p in pairs}
    qmap = {q.id: q for q in db.query(PyqQuestion).filter(PyqQuestion.id.in_(qids)).all()}
    pids = {q.paper_id for q in qmap.values()}
    sids = {q.subject_id for q in qmap.values()}
    papers = db.query(PyqPaper).filter(PyqPaper.id.in_(pids)).all()
    papers_by_id = {p.id: p for p in papers}
    all_subj_papers = db.query(PyqPaper).filter(PyqPaper.subject_id.in_(sids)).all()
    subjects_by_id = {s.id: s.name for s in db.query(Subject.id, Subject.name).filter(Subject.id.in_(sids)).all()}
    labels = build_paper_labels_map(all_subj_papers, subjects_by_id)

    def _ref(q: PyqQuestion) -> PyqDuplicateQuestionRef:
        p = papers_by_id.get(q.paper_id)
        return PyqDuplicateQuestionRef(
            question_id=q.id,
            paper_id=q.paper_id,
            paper_label=labels.get(q.paper_id, p.title if p else "PYQ"),
            document_id=p.document_id if p else None,
            exam_year=p.exam_year if p else None,
            page_number=q.page_number,
            question_number=q.question_number,
            sub_label=q.sub_label,
            marks=q.marks,
            question_text=q.question_text,
        )

    out: list[PyqDuplicatePairOut] = []
    for pr in pairs:
        qa = qmap.get(pr.question_a_id)
        qb = qmap.get(pr.question_b_id)
        if not qa or not qb:
            continue
        if qa.review_status == "rejected" or qb.review_status == "rejected":
            continue
        if verified_only and (qa.review_status != "verified" or qb.review_status != "verified"):
            continue
        try:
            shared = json.loads(pr.shared_terms_json or "[]")
        except Exception:
            shared = []
        out.append(
            PyqDuplicatePairOut(
                id=pr.id,
                match_type=pr.match_type,  # type: ignore[arg-type]
                lexical_score=round(float(pr.lexical_score), 3),
                semantic_score=round(float(pr.semantic_score), 3) if pr.semantic_score is not None else None,
                combined_score=round(float(pr.combined_score), 3),
                shared_terms=shared if isinstance(shared, list) else [],
                question_a=_ref(qa),
                question_b=_ref(qb),
            )
        )
    return out
