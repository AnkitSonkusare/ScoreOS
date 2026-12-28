"""Engine 7: Personalized Student Performance & Mistake Memory.

Zero LLM calls. Reads expanded `pyq_attempts` (marks obtained, max marks, time taken,
is_correct, confidence rating 1–5, mistake category) and joins multi-topic mappings
to produce per-topic mastery, mistake patterns, attempt improvement, and actionable insights.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from sqlalchemy.orm import Session

from app.models.academic import SyllabusTopic, SyllabusUnit
from app.models.pyq import PyqAttempt, PyqQuestion
from app.schemas.pyq_intelligence import PyqPerformanceSummaryOut
from app.services.pyq.analytics import load_question_topic_map

MISTAKE_CATEGORIES: dict[str, str] = {
    "conceptual": "Conceptual mistake",
    "formula": "Formula mistake",
    "calculation": "Calculation mistake",
    "incomplete_answer": "Incomplete answer",
    "missing_keywords": "Missing keywords",
    "poor_presentation": "Poor presentation",
    "time_management": "Time-management issue",
}

_RATING_SCORE = {"got_it": 100.0, "partial": 50.0, "missed": 0.0}


def _attempt_score_pct(att: PyqAttempt, q: PyqQuestion) -> float:
    denom = att.max_marks if (att.max_marks and att.max_marks > 0) else q.marks
    if att.marks_obtained is not None and denom and denom > 0:
        return max(0.0, min(100.0, (float(att.marks_obtained) / float(denom)) * 100.0))
    if att.is_correct is True:
        return 100.0
    if att.is_correct is False:
        return 0.0
    return _RATING_SCORE.get(att.self_rating, 50.0)


def compute_performance_summary(
    db: Session,
    *,
    subject_id: str | None = None,
) -> PyqPerformanceSummaryOut:
    qq = db.query(PyqQuestion).filter(PyqQuestion.review_status != "rejected")
    if subject_id:
        qq = qq.filter(PyqQuestion.subject_id == subject_id)
    questions = qq.all()
    if not questions:
        return PyqPerformanceSummaryOut()

    q_by_id = {q.id: q for q in questions}
    qids = list(q_by_id.keys())
    attempts = (
        db.query(PyqAttempt)
        .filter(PyqAttempt.question_id.in_(qids))
        .order_by(PyqAttempt.attempted_at.asc())
        .all()
    )
    if not attempts:
        return PyqPerformanceSummaryOut()

    qt_map = load_question_topic_map(db, questions)
    topics_by_id = {t.id: t for t in db.query(SyllabusTopic).all()}
    units_by_id = {u.id: u for u in db.query(SyllabusUnit).all()}

    scores: list[float] = []
    times: list[int] = []
    confs: list[int] = []
    mistake_counts: Counter[str] = Counter()

    atts_by_q: dict[str, list[PyqAttempt]] = defaultdict(list)
    topic_scores: dict[str, list[float]] = defaultdict(list)
    topic_mistakes: dict[str, Counter[str]] = defaultdict(Counter)
    topic_attempts: Counter[str] = Counter()
    topic_times: dict[str, list[int]] = defaultdict(list)

    for att in attempts:
        q = q_by_id.get(att.question_id)
        if not q:
            continue
        sc = _attempt_score_pct(att, q)
        scores.append(sc)
        atts_by_q[q.id].append(att)

        if att.time_taken_seconds is not None and att.time_taken_seconds > 0:
            times.append(int(att.time_taken_seconds))
        if att.confidence_rating is not None and 1 <= att.confidence_rating <= 5:
            confs.append(int(att.confidence_rating))
        if att.mistake_category and att.mistake_category in MISTAKE_CATEGORIES:
            mistake_counts[att.mistake_category] += 1

        # Attribute mastery & mistakes across all mapped topics (multi-topic aware!)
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
            topic_scores[tid].append(sc)
            topic_attempts[tid] += 1
            if att.time_taken_seconds is not None and att.time_taken_seconds > 0:
                topic_times[tid].append(int(att.time_taken_seconds))
            if att.mistake_category and att.mistake_category in MISTAKE_CATEGORIES:
                topic_mistakes[tid][att.mistake_category] += 1

    # Improvement tracking across repeated attempts on the same question
    improved_qs = 0
    regressed_qs = 0
    for qid, q_atts in atts_by_q.items():
        if len(q_atts) >= 2:
            q = q_by_id[qid]
            first_s = _attempt_score_pct(q_atts[0], q)
            last_s = _attempt_score_pct(q_atts[-1], q)
            if last_s > first_s + 5:
                improved_qs += 1
            elif last_s < first_s - 5:
                regressed_qs += 1

    mistake_breakdown = [
        {
            "category": cat,
            "label": MISTAKE_CATEGORIES[cat],
            "count": cnt,
            "share_pct": round((cnt / max(1, sum(mistake_counts.values()))) * 100, 1),
        }
        for cat, cnt in mistake_counts.most_common()
    ]

    topic_mastery: list[dict[str, Any]] = []
    insights: list[str] = []

    for tid, sc_list in topic_scores.items():
        t_obj = topics_by_id[tid]
        u_obj = units_by_id.get(t_obj.unit_id)
        avg_m = round(sum(sc_list) / len(sc_list), 1)
        dom_cat = topic_mistakes[tid].most_common(1)[0][0] if topic_mistakes[tid] else None
        dom_label = MISTAKE_CATEGORIES.get(dom_cat) if dom_cat else None
        avg_t = round(sum(topic_times[tid]) / len(topic_times[tid]), 1) if topic_times[tid] else None
        topic_mastery.append(
            {
                "topic_id": tid,
                "topic_title": t_obj.title,
                "unit_label": f"Unit {u_obj.unit_number}" if u_obj else None,
                "attempts": int(topic_attempts[tid]),
                "mastery_pct": avg_m,
                "dominant_mistake": dom_cat,
                "dominant_mistake_label": dom_label,
                "avg_time_seconds": avg_t,
            }
        )
        if dom_cat and dom_label:
            cnt = topic_mistakes[tid][dom_cat]
            if avg_m >= 55 and dom_cat in ("missing_keywords", "poor_presentation", "time_management", "incomplete_answer"):
                insights.append(
                    f"You understand {t_obj.title} ({avg_m:g}%), but lose marks due to {dom_label.lower()} ({cnt}×)."
                )
            elif cnt >= 2 or avg_m < 50:
                insights.append(
                    f"{t_obj.title} needs focused review: {avg_m:g}% mastery, top issue is {dom_label.lower()} ({cnt}×)."
                )

    topic_mastery.sort(key=lambda x: (x["mastery_pct"], -x["attempts"]))

    if not insights and mistake_breakdown:
        top = mistake_breakdown[0]
        insights.append(
            f"Most frequent mark loss across practice: {top['label'].lower()} ({top['count']}×, {top['share_pct']:g}%)."
        )
    if improved_qs > 0:
        insights.append(
            f"You improved on {improved_qs} repeated question(s) across multiple attempts."
        )
    if regressed_qs > 0:
        insights.append(
            f"Revisit {regressed_qs} question(s) where your latest attempt scored lower than earlier."
        )

    avg_score = round(sum(scores) / len(scores), 1) if scores else None
    avg_time = round(sum(times) / len(times), 1) if times else None
    avg_conf = round(sum(confs) / len(confs), 2) if confs else None

    return PyqPerformanceSummaryOut(
        total_attempts=len(attempts),
        unique_questions_attempted=len(atts_by_q),
        avg_score_pct=avg_score,
        avg_time_seconds=avg_time,
        avg_confidence=avg_conf,
        mistake_breakdown=mistake_breakdown,
        topic_mastery=topic_mastery,
        personalized_insights=insights[:6],
    )
