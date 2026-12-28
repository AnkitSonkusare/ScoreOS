"""Engines 8 & 9: 3-Part Prediction, Preparation Strategy & Unified Overview Orchestrator.

Strict separation of the three prediction outputs (NEVER merged into one score):
  1. Historical Probability   — how often the topic appeared in available papers (None if <2 papers)
  2. Trend-Based Estimate     — rising / consistent / cooling / one_off / insufficient_data
  3. Personalized Priority    — High / Medium / Low combining historical weight, SYLLABUS importance,
                                student mastery, open knowledge gaps, resource gaps, and study time.

Untested syllabus topics are NEVER marked unimportant!
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.models.academic import Subject, SyllabusTopic, SyllabusUnit
from app.models.adaptive import KnowledgeGap
from app.models.pyq import (
    PyqAnalyticsSnapshot,
    PyqPaper,
    PyqQuestion,
)
from app.schemas.pyq_intelligence import (
    PyqIntelligenceOverviewOut,
    PyqPerformanceSummaryOut,
    PyqPredictionEvidence,
    PyqStrategyOut,
    PyqTopicStrategyItem,
    PyqTrendsOut,
)
from app.services.pyq import ANALYTICS_VERSION, classify_data_sufficiency, compute_data_hash
from app.services.pyq.analytics import (
    compute_marks_buckets,
    compute_three_way_coverage,
    load_question_topic_map,
)
from app.services.pyq.dedup import list_duplicate_pairs
from app.services.pyq.performance import compute_performance_summary
from app.services.pyq.trends import compute_trends


def _confidence_level(papers_analyzed: int, distinct_papers: int) -> str:
    if papers_analyzed < 2:
        return "insufficient_data"
    if papers_analyzed == 2:
        return "low"
    if papers_analyzed <= 4:
        return "medium" if distinct_papers >= 2 else "low"
    return "high" if distinct_papers >= 2 else "medium"


def compute_prediction_and_strategy(
    db: Session,
    *,
    subject_id: str | None = None,
    verified_only: bool = False,
    available_study_hours: float | None = None,
    trends: PyqTrendsOut | None = None,
    performance: PyqPerformanceSummaryOut | None = None,
    unit_coverage: list[Any] | None = None,
) -> PyqStrategyOut:
    pq = db.query(PyqPaper)
    qq = db.query(PyqQuestion).filter(PyqQuestion.review_status != "rejected")
    tq = db.query(SyllabusTopic)
    uq = db.query(SyllabusUnit)
    gq = db.query(KnowledgeGap).filter(KnowledgeGap.status == "open")
    if subject_id:
        pq = pq.filter(PyqPaper.subject_id == subject_id)
        qq = qq.filter(PyqQuestion.subject_id == subject_id)
        tq = tq.filter(SyllabusTopic.subject_id == subject_id)
        uq = uq.filter(SyllabusUnit.subject_id == subject_id)
        gq = gq.filter(KnowledgeGap.subject_id == subject_id)
    if verified_only:
        qq = qq.filter(PyqQuestion.review_status == "verified")

    papers = pq.all()
    questions = qq.all()
    topics = tq.order_by(SyllabusTopic.sort_order).all()
    units_by_id = {u.id: u for u in uq.all()}
    open_gaps = gq.all()
    papers_analyzed = len(papers)

    days_until_exam: int | None = None
    if subject_id:
        subj = db.query(Subject).filter(Subject.id == subject_id).first()
        if subj and subj.exam_date:
            try:
                raw_ed = subj.exam_date
                if isinstance(raw_ed, str):
                    ex_date = date.fromisoformat(raw_ed.strip()[:10])
                else:
                    ex_date = raw_ed.date() if hasattr(raw_ed, "date") else raw_ed
                if isinstance(ex_date, date):
                    days_until_exam = (ex_date - date.today()).days
            except ValueError:
                days_until_exam = None

    suff, suff_note = classify_data_sufficiency(papers_analyzed)
    if trends is None:
        trends = compute_trends(db, subject_id=subject_id, verified_only=verified_only)
    if performance is None:
        performance = compute_performance_summary(db, subject_id=subject_id)
    if unit_coverage is None:
        _, unit_coverage = compute_three_way_coverage(
            db, subject_id=subject_id, verified_only=verified_only
        )

    trend_by_tid = {t.topic_id: t for t in trends.topic_trends}
    mastery_by_tid = {m["topic_id"]: m for m in performance.topic_mastery}
    gap_tids = {g.topic_id for g in open_gaps if g.topic_id}

    in_resources_by_tid: dict[str, bool] = {}
    for uc in unit_coverage:
        for grp in (
            uc.tested_and_covered,
            uc.in_resources_untested,
            uc.missing_in_resources,
            uc.missing_both,
        ):
            for ci in grp:
                in_resources_by_tid[ci.topic_id] = bool(ci.in_resources)

    # Gather exact marks distribution & paper evidence per topic
    papers_by_id = {p.id: p for p in papers}
    qt_map = load_question_topic_map(db, questions)
    t_marks_dist: dict[str, list[float]] = defaultdict(list)
    t_papers: dict[str, set[str]] = defaultdict(set)
    t_years: dict[str, set[int]] = defaultdict(set)
    t_apps: dict[str, int] = defaultdict(int)
    t_missing_year: set[str] = set()

    for q in questions:
        m_rows = qt_map.get(q.id, [])
        tids: set[str] = set()
        if m_rows:
            for r in m_rows:
                if r.topic_id:
                    tids.add(r.topic_id)
        elif q.topic_id:
            tids.add(q.topic_id)
        p = papers_by_id.get(q.paper_id)
        for tid in tids:
            t_apps[tid] += 1
            t_papers[tid].add(q.paper_id)
            if q.marks is not None:
                t_marks_dist[tid].append(float(q.marks))
            if p and p.exam_year is not None:
                t_years[tid].add(int(p.exam_year))
            else:
                t_missing_year.add(tid)

    # Only rank top-level syllabus topics cleanly (subtopics already roll up in coverage)
    top_topics = [t for t in topics if t.parent_topic_id is None] or topics

    # Time pressure check (never invents fake hours — just adjusts recommendation copy)
    tight_time = (
        (available_study_hours is not None and available_study_hours <= 12)
        or (days_until_exam is not None and 0 <= days_until_exam <= 5)
    )

    items: list[PyqTopicStrategyItem] = []
    for t in top_topics:
        u_obj = units_by_id.get(t.unit_id)
        u_label = f"Unit {u_obj.unit_number}" if u_obj else None
        apps = t_apps.get(t.id, 0)
        dp = len(t_papers.get(t.id, set()))
        yrs = sorted(t_years.get(t.id, set()))
        m_dist = sorted(t_marks_dist.get(t.id, []))
        in_res = in_resources_by_tid.get(t.id, False)
        is_untested = apps == 0
        m_info = mastery_by_tid.get(t.id)
        mastery_pct = float(m_info["mastery_pct"]) if m_info else None
        dom_mistake = m_info.get("dominant_mistake_label") if m_info else None
        has_gap = t.id in gap_tids

        # 1. Historical Probability (STRICTLY SEPARATE — None if <2 papers!)
        if papers_analyzed < 2:
            hist_prob: float | None = None
            hist_label = f"Insufficient data ({papers_analyzed} paper)"
        elif is_untested:
            hist_prob = 0.0
            hist_label = f"0/{papers_analyzed} papers (not yet seen)"
        else:
            hist_prob = round(min(1.0, dp / papers_analyzed), 2)
            hist_label = f"{dp}/{papers_analyzed} papers ({int(hist_prob * 100)}%)"

        # 2. Trend-Based Estimate (STRICTLY SEPARATE from historical & priority!)
        tr = trend_by_tid.get(t.id)
        if papers_analyzed < 2:
            trend_est = "insufficient_data"
            trend_note = "Need 2+ papers to detect trajectory."
        elif tr is None:
            trend_est = "insufficient_data" if papers_analyzed < 3 else "one_off"
            trend_note = "Not seen in available PYQs — keep in syllabus coverage."
        else:
            trend_est = tr.trajectory
            trend_note = tr.rationale

        # Evidence block
        missing_notes: list[str] = []
        if papers_analyzed < 2:
            missing_notes.append("Only 1 paper uploaded")
        if t.id in t_missing_year:
            missing_notes.append("Some papers missing exam year")
        if not in_res:
            missing_notes.append("No linked study notes found")
        evidence = PyqPredictionEvidence(
            papers_analyzed=papers_analyzed,
            appearances=apps,
            distinct_papers=dp,
            years_observed=yrs,
            marks_distribution=m_dist,
            confidence_level=_confidence_level(papers_analyzed, dp),  # type: ignore[arg-type]
            missing_data_note="; ".join(missing_notes) if missing_notes else None,
        )

        # 3. Personalized Preparation Priority (NEVER calls untested syllabus topics unimportant!)
        score = 30  # Fair syllabus baseline so every syllabus topic matters
        reasons: list[str] = []

        if not is_untested:
            if papers_analyzed >= 2 and dp >= max(2, papers_analyzed - 1):
                score += 28
                reasons.append(f"Recurring ({dp}/{papers_analyzed} papers)")
            elif dp >= 2:
                score += 22
                reasons.append(f"Seen in {dp} papers")
            else:
                score += 12
                reasons.append("Appeared in uploaded PYQ")

            if trend_est == "rising":
                score += 12
                reasons.append("rising marks trend")
            avg_marks = (sum(m_dist) / len(m_dist)) if m_dist else 0.0
            if avg_marks >= 6:
                score += 8
                reasons.append(f"high weightage (~{avg_marks:g}M)")
        else:
            # Untested syllabus topics remain Medium priority by default — never dismissed as Low!
            score = 42
            reasons.append("In official syllabus (not yet seen in uploaded PYQs — do not skip blindly)")

        if mastery_pct is not None:
            if mastery_pct < 50:
                score += 22
                reasons.append(f"weak mastery ({mastery_pct:g}%)")
            elif mastery_pct < 75:
                score += 10
                reasons.append(f"partial mastery ({mastery_pct:g}%)")
            else:
                score -= 18
                reasons.append(f"strong mastery ({mastery_pct:g}%)")
        elif not is_untested:
            reasons.append("not yet practiced")

        if has_gap:
            score += 14
            reasons.append("open knowledge gap")
        if not in_res:
            score += 8
            reasons.append("missing study resources")

        score = max(10, min(100, score))
        if score >= 68:
            prio = "High"
        elif score >= 40:
            prio = "Medium"
        else:
            prio = "Low"

        # Untested topics are NEVER downgraded to Low solely for having 0 PYQs
        if is_untested and prio == "Low" and (mastery_pct is None or mastery_pct < 75):
            prio = "Medium"

        # Concrete next-step action
        if not in_res and not is_untested:
            action = "Upload notes for this topic, then attempt its past questions."
        elif not in_res and is_untested:
            action = "Review syllabus fundamentals and add reference notes so there are no blind spots."
        elif dom_mistake:
            action = f"Target your top mark leak ({dom_mistake.lower()}) on a timed rewrite."
        elif mastery_pct is not None and mastery_pct >= 75:
            action = "Quick formula/key-points revision only — focus time on weaker topics."
        elif is_untested:
            action = "Cover core definitions and 1–2 practice problems for full syllabus safety."
        elif tight_time:
            action = "Solve the highest-mark past question on this topic under exam timing."
        else:
            action = "Study notes, then solve all past questions and log any mistakes."

        items.append(
            PyqTopicStrategyItem(
                topic_id=t.id,
                topic_title=t.title,
                unit_label=u_label,
                historical_probability=hist_prob,
                historical_label=hist_label,
                trend_estimate=trend_est,  # type: ignore[arg-type]
                trend_note=trend_note,
                preparation_priority=prio,  # type: ignore[arg-type]
                priority_score=score,
                reason=" · ".join(reasons) if reasons else "Part of official syllabus",
                recommended_action=action,
                mastery_pct=mastery_pct,
                dominant_mistake=dom_mistake,
                in_resources=in_res,
                is_untested_syllabus=is_untested,
                evidence=evidence,
            )
        )

    prio_rank = {"High": 0, "Medium": 1, "Low": 2}
    items.sort(key=lambda x: (prio_rank.get(x.preparation_priority, 9), -x.priority_score))

    return PyqStrategyOut(
        subject_id=subject_id,
        days_until_exam=days_until_exam,
        available_study_hours=available_study_hours,
        data_sufficiency=suff,  # type: ignore[arg-type]
        sufficiency_note=suff_note,
        items=items,
    )


def build_intelligence_overview(
    db: Session,
    *,
    subject_id: str | None = None,
    verified_only: bool = False,
    available_study_hours: float | None = None,
) -> PyqIntelligenceOverviewOut:
    pq = db.query(PyqPaper)
    qq = db.query(PyqQuestion).filter(PyqQuestion.review_status != "rejected")
    if subject_id:
        pq = pq.filter(PyqPaper.subject_id == subject_id)
        qq = qq.filter(PyqQuestion.subject_id == subject_id)

    all_papers = pq.all()
    all_questions = qq.all()
    active_questions = (
        [q for q in all_questions if q.review_status == "verified"]
        if verified_only
        else all_questions
    )

    verified_papers_count = sum(1 for p in all_papers if p.verification_status == "verified")
    verified_q_count = sum(1 for q in all_questions if q.review_status == "verified")
    needs_rev_count = sum(1 for q in all_questions if q.review_status == "needs_review")

    cov_summary, unit_cov = compute_three_way_coverage(
        db, subject_id=subject_id, verified_only=verified_only
    )
    marks_buckets = compute_marks_buckets(active_questions)
    duplicates = list_duplicate_pairs(
        db, subject_id=subject_id, verified_only=verified_only
    )
    trends = compute_trends(db, subject_id=subject_id, verified_only=verified_only)
    performance = compute_performance_summary(db, subject_id=subject_id)
    strategy = compute_prediction_and_strategy(
        db,
        subject_id=subject_id,
        verified_only=verified_only,
        available_study_hours=available_study_hours,
        trends=trends,
        performance=performance,
        unit_coverage=unit_cov,
    )

    hash_payload = {
        "v": ANALYTICS_VERSION,
        "sid": subject_id,
        "vo": verified_only,
        "papers": sorted((p.id, p.exam_year, p.verification_status) for p in all_papers),
        "qs": sorted((q.id, q.marks, q.topic_id, q.review_status) for q in active_questions),
        "dups": len(duplicates),
        "atts": performance.total_attempts,
        "cov": cov_summary,
    }
    data_hash = compute_data_hash(hash_payload)

    out = PyqIntelligenceOverviewOut(
        subject_id=subject_id,
        analytics_version=ANALYTICS_VERSION,
        verified_only=verified_only,
        data_hash=data_hash,
        papers_count=len(all_papers),
        verified_papers_count=verified_papers_count,
        questions_count=len(active_questions),
        verified_questions_count=verified_q_count,
        needs_review_count=needs_rev_count,
        duplicate_pairs_count=len(duplicates),
        coverage_summary=cov_summary,
        unit_coverage=unit_cov,
        marks_buckets=marks_buckets,
        duplicates=duplicates,
        trends=trends,
        performance=performance,
        strategy=strategy,
    )

    # Persist lightweight reproducible snapshot for subject-scoped views
    if subject_id:
        existing = (
            db.query(PyqAnalyticsSnapshot)
            .filter(
                PyqAnalyticsSnapshot.subject_id == subject_id,
                PyqAnalyticsSnapshot.data_hash == data_hash,
                PyqAnalyticsSnapshot.verified_only == verified_only,
            )
            .first()
        )
        if not existing:
            compact_snap = {
                "data_hash": data_hash,
                "papers_count": out.papers_count,
                "questions_count": out.questions_count,
                "duplicate_pairs_count": out.duplicate_pairs_count,
                "coverage_summary": cov_summary,
                "top_priorities": [
                    {
                        "topic": i.topic_title,
                        "priority": i.preparation_priority,
                        "hist": i.historical_label,
                        "trend": i.trend_estimate,
                        "in_resources": i.in_resources,
                    }
                    for i in strategy.items[:15]
                ],
                "setter_patterns": trends.setter_patterns.model_dump(),
                "performance": {
                    "total_attempts": performance.total_attempts,
                    "avg_score_pct": performance.avg_score_pct,
                    "insights": performance.personalized_insights,
                },
            }
            db.add(
                PyqAnalyticsSnapshot(
                    subject_id=subject_id,
                    analytics_version=ANALYTICS_VERSION,
                    data_hash=data_hash,
                    verified_only=verified_only,
                    payload_json=json.dumps(compact_snap, ensure_ascii=False),
                )
            )
            db.commit()

    return out
