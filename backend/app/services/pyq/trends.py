"""Engine 6: Deterministic Exam Trend Analysis.

Computes year-wise & paper-wise trajectories, rising/consistent/cooling/one-off
topic classifications, marks shifts, question-type shifts across years, and
topic×year heat matrices — strictly gated by honest data sufficiency.
"""
from __future__ import annotations

from collections import Counter, defaultdict

from sqlalchemy.orm import Session

from app.models.academic import SyllabusTopic, SyllabusUnit
from app.models.pyq import PyqPaper, PyqQuestion
from app.schemas.pyq_intelligence import (
    PyqTopicTrendOut,
    PyqTrendsOut,
    PyqYearTopicCell,
)
from app.services.pyq import classify_data_sufficiency
from app.services.pyq.analytics import load_question_topic_map
from app.services.pyq.evolution import analyze_setter_patterns, build_evolution_chains


def compute_trends(
    db: Session,
    *,
    subject_id: str | None = None,
    verified_only: bool = False,
) -> PyqTrendsOut:
    pq = db.query(PyqPaper)
    qq = db.query(PyqQuestion).filter(PyqQuestion.review_status != "rejected")
    if subject_id:
        pq = pq.filter(PyqPaper.subject_id == subject_id)
        qq = qq.filter(PyqQuestion.subject_id == subject_id)
    if verified_only:
        qq = qq.filter(PyqQuestion.review_status == "verified")

    papers = pq.all()
    questions = qq.all()
    papers_by_id = {p.id: p for p in papers}
    units_by_id = {u.id: u for u in db.query(SyllabusUnit).all()}
    topics_by_id = {t.id: t for t in db.query(SyllabusTopic).all()}
    qt_map = load_question_topic_map(db, questions)

    years_seen = sorted({int(p.exam_year) for p in papers if p.exam_year is not None})
    suff, note = classify_data_sufficiency(len(papers))

    # Year-wise question type shifts
    type_shifts: dict[str, dict[str, int]] = {}
    t_year_counts: dict[str, Counter[str]] = defaultdict(Counter)
    t_year_marks: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    t_papers: dict[str, set[str]] = defaultdict(set)
    t_years: dict[str, set[int]] = defaultdict(set)
    t_marks_all: dict[str, list[float]] = defaultdict(list)

    for q in questions:
        p = papers_by_id.get(q.paper_id)
        yr_num = p.exam_year if p else None
        yr_key = str(yr_num) if yr_num else "Unknown"
        type_shifts.setdefault(yr_key, {})
        type_shifts[yr_key][q.question_type] = type_shifts[yr_key].get(q.question_type, 0) + 1

        m_rows = qt_map.get(q.id, [])
        tids: set[str] = set()
        if m_rows:
            for r in m_rows:
                if r.topic_id:
                    tids.add(r.topic_id)
        elif q.topic_id:
            tids.add(q.topic_id)

        for tid in tids:
            if tid not in topics_by_id:
                continue
            t_year_counts[tid][yr_key] += 1
            t_year_marks[tid][yr_key] += float(q.marks or 0.0)
            t_papers[tid].add(q.paper_id)
            if yr_num is not None:
                t_years[tid].add(int(yr_num))
            if q.marks is not None:
                t_marks_all[tid].append(float(q.marks))

    # Classify each topic trajectory honestly
    topic_trends: list[PyqTopicTrendOut] = []
    marks_matrix: list[PyqYearTopicCell] = []
    total_papers = len(papers)
    mid_year = (years_seen[0] + years_seen[-1]) / 2.0 if len(years_seen) >= 2 else None

    for tid, counts in t_year_counts.items():
        t_obj = topics_by_id[tid]
        u_obj = units_by_id.get(t_obj.unit_id)
        apps = sum(counts.values())
        dp = len(t_papers[tid])
        yrs = sorted(t_years[tid])
        tot_m = round(sum(t_year_marks[tid].values()), 1)
        avg_m = round(sum(t_marks_all[tid]) / len(t_marks_all[tid]), 1) if t_marks_all[tid] else 0.0

        early_m: float | None = None
        recent_m: float | None = None
        if total_papers < 2:
            traj = "insufficient_data"
            rationale = "Only 1 paper available — cannot infer a historical trend yet."
        elif len(years_seen) >= 2 and mid_year is not None:
            early_m = round(sum(v for y, v in t_year_marks[tid].items() if y.isdigit() and int(y) < mid_year), 1)
            recent_m = round(sum(v for y, v in t_year_marks[tid].items() if y.isdigit() and int(y) >= mid_year), 1)
            if dp == 1 and yrs and yrs[0] < years_seen[-1]:
                traj = "one_off"
                rationale = f"Appeared in 1 paper ({yrs[0]}), not seen in newer papers."
            elif dp >= max(2, total_papers - 1) and abs(recent_m - early_m) <= 3.0:
                traj = "consistent"
                rationale = f"Asked steadily across {dp}/{total_papers} papers."
            elif recent_m > early_m + 1.5:
                traj = "rising"
                rationale = f"Marks contribution rose from {early_m:g}M to {recent_m:g}M across years."
            elif early_m > recent_m + 1.5:
                traj = "cooling"
                rationale = f"Marks contribution declined from {early_m:g}M to {recent_m:g}M."
            elif dp >= 2:
                traj = "consistent"
                rationale = f"Repeated across {dp}/{total_papers} papers."
            else:
                traj = "one_off"
                rationale = f"Single appearance across {total_papers} papers."
        else:
            # Multiple papers in the same year
            if dp >= 2:
                traj = "consistent"
                rationale = f"Appeared across {dp}/{total_papers} papers (same year — add other years for YoY trends)."
            else:
                traj = "one_off"
                rationale = f"Single appearance across {total_papers} papers."

        topic_trends.append(
            PyqTopicTrendOut(
                topic_id=tid,
                topic_title=t_obj.title,
                unit_label=f"Unit {u_obj.unit_number}" if u_obj else None,
                trajectory=traj,  # type: ignore[arg-type]
                appearances=apps,
                distinct_papers=dp,
                years_observed=yrs,
                total_marks=tot_m,
                avg_marks=avg_m,
                early_marks=early_m,
                recent_marks=recent_m,
                rationale=rationale,
            )
        )
        marks_matrix.append(
            PyqYearTopicCell(
                topic_id=tid,
                topic_title=t_obj.title,
                by_year=dict(counts),
                marks_by_year={k: round(v, 1) for k, v in t_year_marks[tid].items()},
            )
        )

    order_rank = {"rising": 0, "consistent": 1, "cooling": 2, "one_off": 3, "insufficient_data": 4}
    topic_trends.sort(key=lambda x: (order_rank.get(x.trajectory, 9), -x.distinct_papers, -x.total_marks))
    marks_matrix.sort(key=lambda c: sum(c.marks_by_year.values()), reverse=True)

    return PyqTrendsOut(
        data_sufficiency=suff,  # type: ignore[arg-type]
        papers_analyzed=total_papers,
        years_span=years_seen,
        note=note,
        topic_trends=topic_trends,
        type_shifts_by_year=dict(sorted(type_shifts.items())),
        marks_matrix=marks_matrix[:20],
        evolution_chains=build_evolution_chains(db, subject_id=subject_id, verified_only=verified_only),
        setter_patterns=analyze_setter_patterns(db, subject_id=subject_id, verified_only=verified_only),
    )
