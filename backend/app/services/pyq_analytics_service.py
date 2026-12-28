from __future__ import annotations

from collections import defaultdict
from datetime import date

from sqlalchemy.orm import Session

from app.models.academic import Subject, SyllabusTopic, SyllabusUnit
from app.models.adaptive import KnowledgeGap
from app.models.pyq import PyqCluster, PyqPaper, PyqQuestion
from app.schemas.pyq import (
    PyqAnalyticsOut,
    PyqClusterEvidenceItem,
    PyqClusterOut,
    PyqPaperStat,
    PyqTopicAppearanceItem,
    PyqTopicOverlapStat,
    PyqTopicStat,
    PyqTypeStat,
    PyqUnitStat,
    PyqYearStat,
    UntestedTopicItem,
)
from app.services.pyq_validator import build_paper_labels_map

TYPE_LABELS: dict[str, str] = {
    "mcq": "MCQ",
    "definition": "Definition",
    "short_answer": "Short Answer",
    "long_answer": "Long Answer",
    "numerical": "Numerical",
    "derivation": "Derivation",
    "diagram": "Diagram",
    "comparison": "Comparison",
    "case_based": "Case-Based",
    "programming": "Programming",
    "explanation": "Explanation",
}


def get_pyq_analytics(db: Session, *, subject_id: str | None = None) -> PyqAnalyticsOut:
    pq = db.query(PyqPaper)
    qq = db.query(PyqQuestion)
    cq = db.query(PyqCluster)
    if subject_id:
        pq = pq.filter(PyqPaper.subject_id == subject_id)
        qq = qq.filter(PyqQuestion.subject_id == subject_id)
        cq = cq.filter(PyqCluster.subject_id == subject_id)

    papers = pq.all()
    questions = qq.all()
    clusters_raw = cq.all()

    papers_by_id = {p.id: p for p in papers}
    subjects_by_id = {s.id: s.name for s in db.query(Subject.id, Subject.name).all()}
    paper_labels = build_paper_labels_map(papers, subjects_by_id)

    units_q = db.query(SyllabusUnit)
    topics_q = db.query(SyllabusTopic)
    if subject_id:
        units_q = units_q.filter(SyllabusUnit.subject_id == subject_id)
        topics_q = topics_q.filter(SyllabusTopic.subject_id == subject_id)
    units_by_id = {u.id: u for u in units_q.all()}
    topics_all = topics_q.all()
    topics_by_id = {t.id: t for t in topics_all}

    gaps_q = db.query(KnowledgeGap).filter(
        KnowledgeGap.status.in_(["open", "improving"]),
        KnowledgeGap.gap_type == "understanding",
    )
    if subject_id:
        gaps_q = gaps_q.filter(KnowledgeGap.subject_id == subject_id)
    open_gaps = gaps_q.all()
    gap_concepts = {g.concept.strip().lower() for g in open_gaps}
    gap_topic_ids = {g.topic_id for g in open_gaps if g.topic_id}

    by_unit_map: dict[str | None, dict[str, float]] = defaultdict(lambda: {"count": 0.0, "marks": 0.0})
    by_year_map: dict[str, dict[str, float]] = defaultdict(lambda: {"count": 0.0, "marks": 0.0})
    by_type_map: dict[str, dict[str, float]] = defaultdict(lambda: {"count": 0.0, "marks": 0.0})
    by_topic_map: dict[str, dict[str, object]] = {}

    repeated_q_count = 0
    embedded_count = 0
    flagged_count = 0
    seen_topic_ids: set[str] = set()
    cur_year = date.today().year

    # Treat saved DB q.topic_id as primary truth (never override it with regex matching at read time)
    q_topics_map: dict[str, list[SyllabusTopic]] = {
        q.id: ([topics_by_id[q.topic_id]] if (q.topic_id and q.topic_id in topics_by_id) else [])
        for q in questions
    }

    for q in questions:
        marks = float(q.marks or 0.0)
        paper = papers_by_id.get(q.paper_id)
        year_val = paper.exam_year if paper else None

        if q.cluster_id:
            repeated_q_count += 1
        if q.is_embedded:
            embedded_count += 1
        if q.is_flagged_revision:
            flagged_count += 1

        ub = by_unit_map[q.unit_id]
        ub["count"] += 1
        ub["marks"] += marks

        yr_key = str(year_val) if year_val else "Unknown"
        yb = by_year_map[yr_key]
        yb["count"] += 1
        yb["marks"] += marks

        tb = by_type_map[q.question_type]
        tb["count"] += 1
        tb["marks"] += marks

        for t_obj in q_topics_map.get(q.id, []):
            seen_topic_ids.add(t_obj.id)
            t_key = t_obj.id
            if t_key not in by_topic_map:
                u_obj = units_by_id.get(t_obj.unit_id)
                by_topic_map[t_key] = {
                    "topic_id": t_obj.id,
                    "topic_title": t_obj.title,
                    "unit_label": f"Unit {u_obj.unit_number}" if u_obj else None,
                    "count": 0,
                    "marks": 0.0,
                    "latest_year": None,
                    "repeat_hits": 0,
                    "has_open_gap": t_obj.id in gap_topic_ids or t_obj.title.strip().lower() in gap_concepts,
                }
            entry = by_topic_map[t_key]
            entry["count"] = int(entry["count"]) + 1  # type: ignore[arg-type]
            entry["marks"] = float(entry["marks"]) + marks  # type: ignore[arg-type]
            if q.cluster_id:
                entry["repeat_hits"] = int(entry["repeat_hits"]) + 1  # type: ignore[arg-type]
            if year_val and (entry["latest_year"] is None or year_val > int(entry["latest_year"])):  # type: ignore[arg-type]
                entry["latest_year"] = year_val

    by_unit: list[PyqUnitStat] = []
    for uid, vals in by_unit_map.items():
        u = units_by_id.get(uid) if uid else None
        lbl = f"Unit {u.unit_number}: {u.title}" if u else "Unmapped Unit"
        by_unit.append(
            PyqUnitStat(
                unit_id=uid,
                unit_label=lbl,
                question_count=int(vals["count"]),
                total_marks=round(vals["marks"], 1),
            )
        )
    by_unit.sort(key=lambda x: (x.total_marks, x.question_count), reverse=True)

    by_year = [
        PyqYearStat(
            year=yr,
            question_count=int(vals["count"]),
            total_marks=round(vals["marks"], 1),
        )
        for yr, vals in sorted(by_year_map.items(), key=lambda kv: kv[0])
    ]

    by_paper_map: dict[str, dict[str, float]] = defaultdict(lambda: {"count": 0.0, "marks": 0.0})
    for q in questions:
        by_paper_map[q.paper_id]["count"] += 1
        by_paper_map[q.paper_id]["marks"] += float(q.marks or 0.0)
    by_paper = [
        PyqPaperStat(
            paper_id=p.id,
            paper_label=paper_labels.get(p.id, p.title),
            paper_title=p.title,
            question_count=int(by_paper_map[p.id]["count"]),
            total_marks=round(by_paper_map[p.id]["marks"], 1),
        )
        for p in sorted(papers, key=lambda x: ((x.exam_year or 0), x.created_at))
    ]

    # Cross-paper overlapping syllabus topics (using multi-topic matches!)
    topic_apps: dict[str, list[PyqQuestion]] = defaultdict(list)
    for q in questions:
        for t_obj in q_topics_map.get(q.id, []):
            topic_apps[t_obj.id].append(q)
    repeated_topics: list[PyqTopicOverlapStat] = []
    for tid, t_qs in topic_apps.items():
        dp_count = len({x.paper_id for x in t_qs})
        if dp_count < 2:
            continue
        t_obj = topics_by_id[tid]
        u_obj = units_by_id.get(t_obj.unit_id)
        apps = [
            PyqTopicAppearanceItem(
                question_id=x.id,
                paper_id=x.paper_id,
                paper_label=paper_labels.get(x.paper_id, "PYQ Paper"),
                question_number=x.question_number,
                sub_label=x.sub_label,
                marks=x.marks,
            )
            for x in sorted(t_qs, key=lambda x: (paper_labels.get(x.paper_id, ""), x.sort_order))
        ]
        repeated_topics.append(
            PyqTopicOverlapStat(
                topic_id=tid,
                topic_title=t_obj.title,
                unit_label=f"Unit {u_obj.unit_number}" if u_obj else None,
                distinct_papers_count=dp_count,
                total_marks=round(sum(float(x.marks or 0.0) for x in t_qs), 1),
                appearances=apps,
            )
        )
    repeated_topics.sort(key=lambda x: (x.distinct_papers_count, x.total_marks), reverse=True)

    by_type = [
        PyqTypeStat(
            question_type=qt,
            label=TYPE_LABELS.get(qt, qt.replace("_", " ").title()),
            count=int(vals["count"]),
            total_marks=round(vals["marks"], 1),
        )
        for qt, vals in sorted(by_type_map.items(), key=lambda kv: kv[1]["count"], reverse=True)
    ]

    # Compute transparent 0-100 Priority Score (frequency + marks + recency + open knowledge gaps)
    max_freq = max((int(e["count"]) for e in by_topic_map.values()), default=1) or 1  # type: ignore[arg-type]
    max_marks = max((float(e["marks"]) for e in by_topic_map.values()), default=1.0) or 1.0  # type: ignore[arg-type]
    top_topics: list[PyqTopicStat] = []
    for e in by_topic_map.values():
        cnt = int(e["count"])  # type: ignore[arg-type]
        mks = float(e["marks"])  # type: ignore[arg-type]
        ly = int(e["latest_year"]) if e["latest_year"] is not None else None  # type: ignore[arg-type]
        rep = int(e["repeat_hits"])  # type: ignore[arg-type]
        has_gap = bool(e["has_open_gap"])

        freq_part = (cnt / max_freq) * 35
        marks_part = (mks / max_marks) * 30
        recency_part = (15 if ly and cur_year - ly <= 2 else (8 if ly and cur_year - ly <= 4 else 4))
        repeat_part = min(10, rep * 4)
        gap_part = 10 if has_gap else 0
        score = min(100, round(freq_part + marks_part + recency_part + repeat_part + gap_part))

        top_topics.append(
            PyqTopicStat(
                topic_id=str(e["topic_id"]),
                topic_title=str(e["topic_title"]),
                unit_label=str(e["unit_label"]) if e["unit_label"] else None,
                question_count=cnt,
                total_marks=round(mks, 1),
                latest_year=ly,
                repeat_hits=rep,
                has_open_gap=has_gap,
                priority_score=score,
            )
        )
    top_topics.sort(key=lambda x: (x.priority_score, x.question_count), reverse=True)

    untested = [
        UntestedTopicItem(
            topic_id=t.id,
            topic_title=t.title,
            unit_id=t.unit_id,
            unit_label=(
                f"Unit {units_by_id[t.unit_id].unit_number}: {units_by_id[t.unit_id].title}"
                if t.unit_id in units_by_id
                else "Unit"
            ),
        )
        for t in topics_all
        if t.id not in seen_topic_ids
    ]

    # Expand cluster evidence
    qs_by_cluster: dict[str, list[PyqQuestion]] = defaultdict(list)
    for q in questions:
        if q.cluster_id:
            qs_by_cluster[q.cluster_id].append(q)

    clusters: list[PyqClusterOut] = []
    for cl in sorted(clusters_raw, key=lambda c: (c.occurrence_count, c.total_marks_seen), reverse=True):
        evidence: list[PyqClusterEvidenceItem] = []
        for mq in qs_by_cluster.get(cl.id, []):
            p = papers_by_id.get(mq.paper_id)
            evidence.append(
                PyqClusterEvidenceItem(
                    question_id=mq.id,
                    paper_id=mq.paper_id,
                    paper_title=p.title if p else "PYQ Paper",
                    paper_label=paper_labels.get(mq.paper_id, p.title if p else "PYQ Paper"),
                    exam_name=p.exam_name if p else None,
                    exam_year=p.exam_year if p else None,
                    question_number=mq.question_number,
                    sub_label=mq.sub_label,
                    marks=mq.marks,
                    page_number=mq.page_number,
                    document_id=p.document_id if p else None,
                    question_text=mq.question_text,
                )
            )
        evidence.sort(key=lambda x: (x.exam_year or 0, x.paper_label or "", x.question_number), reverse=True)
        distinct_papers = len({ev.paper_id for ev in evidence})
        if distinct_papers < 2:
            continue
        clusters.append(
            PyqClusterOut(
                id=cl.id,
                subject_id=cl.subject_id,
                subject_name=subjects_by_id.get(cl.subject_id),
                canonical_question=cl.canonical_question,
                match_type=cl.match_type,
                occurrence_count=len(evidence),
                distinct_papers_count=distinct_papers,
                year_span=cl.year_span,
                total_marks_seen=cl.total_marks_seen,
                questions=evidence,
            )
        )

    match_rank = {"exact": 0, "near_duplicate": 1, "conceptual": 2, "same_type": 3}
    clusters.sort(key=lambda c: (match_rank.get(c.match_type, 9), -c.distinct_papers_count, -c.total_marks_seen))
    same_q_count = sum(1 for c in clusters if c.match_type != "same_type")
    same_t_count = sum(1 for c in clusters if c.match_type == "same_type")

    return PyqAnalyticsOut(
        subject_id=subject_id,
        papers_count=len(papers),
        questions_count=len(questions),
        embedded_count=embedded_count,
        repeated_clusters_count=len(clusters),
        same_question_clusters_count=same_q_count,
        same_type_clusters_count=same_t_count,
        repeated_questions_count=sum(c.occurrence_count for c in clusters),
        flagged_count=flagged_count,
        untested_topics_count=len(untested),
        by_unit=by_unit,
        by_year=by_year,
        by_paper=by_paper,
        by_type=by_type,
        top_topics=top_topics[:15],
        repeated_topics=repeated_topics,
        untested_topics=untested,
        clusters=clusters,
    )


def get_hot_pyq_summary_for_prompt(db: Session, subject_id: str | None) -> str | None:
    """Returns a tiny ~15-token 1-line summary of top PYQ topics for AI Chat's <adaptive_profile>."""
    if not subject_id:
        return None
    if db.query(PyqQuestion.id).filter(PyqQuestion.subject_id == subject_id).first() is None:
        return None
    analytics = get_pyq_analytics(db, subject_id=subject_id)
    if not analytics.top_topics:
        return None
    parts = [
        f"{t.topic_title}(x{t.question_count},{int(t.total_marks)}M)"
        for t in analytics.top_topics[:3]
    ]
    return "; ".join(parts)
