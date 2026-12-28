"""Engine 5: Question Evolution Intelligence & Question Setter Pattern Analysis.

100% deterministic Python (0 LLM calls, 0 hardcoded subject vocabulary).
- Detects HOW questions evolve on the same concept across papers/years:
    * depth_escalation (e.g. 2M Define -> 5M Explain -> 10M Apply/Analyze)
    * marks_shift (significant marks jump/drop for the same concept)
    * format_shift (theory/definition -> numerical/derivation/application)
    * numerical_variation (same structure/pattern, changed numeric values)
    * concept_combination (multi-topic compound question joining previously separate concepts)
    * reworded_repeat (same concept, different phrasing across papers)
- Analyzes Question Setter Patterns (command words, theory vs numerical balance,
  co-occurring topic pairs, marks buckets, choice rules, section distribution)
  explicitly gated by honest data sufficiency.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from itertools import combinations
from typing import Any

from sqlalchemy.orm import Session

from app.models.academic import Subject, SyllabusTopic, SyllabusUnit
from app.models.pyq import PyqPaper, PyqQuestion
from app.schemas.pyq_intelligence import (
    PyqEvolutionChainOut,
    PyqEvolutionStep,
    PyqSetterPatternsOut,
    PyqTopicPairOut,
)
from app.services.pyq import classify_data_sufficiency
from app.services.pyq.analytics import compute_marks_buckets, load_question_topic_map
from app.services.pyq_validator import build_paper_labels_map

# Universal academic exam command verbs (Bloom-aligned, 100% subject-agnostic)
_COMMAND_VERBS: tuple[str, ...] = (
    "define", "state", "list", "name", "identify", "outline",
    "explain", "describe", "discuss", "illustrate", "summarize", "elaborate", "justify",
    "derive", "prove", "show that", "obtain", "verify",
    "calculate", "compute", "find", "determine", "evaluate", "solve", "estimate",
    "compare", "distinguish", "differentiate", "contrast", "analyze", "analyse", "critique",
    "draw", "sketch", "diagram", "plot", "label",
    "design", "construct", "implement", "write", "formulate", "apply",
)
_COG_RANK = {"remember": 1, "understand": 2, "apply": 3, "analyze": 4}
_THEORY_TYPES = {"definition", "short_answer", "long_answer", "explanation", "comparison", "mcq"}
_APPLIED_TYPES = {"numerical", "derivation", "programming", "case_based", "diagram"}
_NUM_STRIP_RE = re.compile(r"\b\d+(?:\.\d+)?\b")
_CHOICE_RE = re.compile(r"\b(?:solve|attempt|answer)\s+any\b|\bor\b", re.IGNORECASE)


def extract_command_word(text: str) -> str | None:
    low = (text or "").lower().strip()
    # Look at the first ~140 chars where the primary instruction verb appears
    head = low[:140]
    for verb in _COMMAND_VERBS:
        if re.search(rf"\b{re.escape(verb)}\b", head):
            return verb.title()
    return None


def _normalized_without_numbers(text: str) -> str:
    s = _NUM_STRIP_RE.sub("#", (text or "").lower())
    s = re.sub(r"[^a-z#\s]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def build_evolution_chains(
    db: Session,
    *,
    subject_id: str | None = None,
    verified_only: bool = False,
) -> list[PyqEvolutionChainOut]:
    pq = db.query(PyqPaper)
    qq = db.query(PyqQuestion).filter(PyqQuestion.review_status != "rejected")
    if subject_id:
        pq = pq.filter(PyqPaper.subject_id == subject_id)
        qq = qq.filter(PyqQuestion.subject_id == subject_id)
    if verified_only:
        qq = qq.filter(PyqQuestion.review_status == "verified")

    papers = pq.all()
    questions = qq.all()
    if len(papers) < 2 or len(questions) < 2:
        return []

    papers_by_id = {p.id: p for p in papers}
    subjects_by_id = {s.id: s.name for s in db.query(Subject.id, Subject.name).all()}
    labels = build_paper_labels_map(papers, subjects_by_id)
    units_by_id = {u.id: u for u in db.query(SyllabusUnit).all()}
    topics_by_id = {t.id: t for t in db.query(SyllabusTopic).all()}
    qt_map = load_question_topic_map(db, questions)

    # Group questions by topic (supporting multi-topic memberships!)
    qs_by_topic: dict[str, list[PyqQuestion]] = defaultdict(list)
    q_topic_counts: dict[str, int] = {}
    for q in questions:
        m_rows = qt_map.get(q.id, [])
        tids: set[str] = set()
        if m_rows:
            for r in m_rows:
                if r.topic_id:
                    tids.add(r.topic_id)
        elif q.topic_id:
            tids.add(q.topic_id)
        q_topic_counts[q.id] = len(tids)
        for tid in tids:
            if tid in topics_by_id:
                qs_by_topic[tid].append(q)

    chains: list[PyqEvolutionChainOut] = []
    for tid, t_qs in qs_by_topic.items():
        distinct_papers = {q.paper_id for q in t_qs}
        if len(distinct_papers) < 2:
            continue

        # Sort chronologically (year, then paper label, then sort_order)
        ordered = sorted(
            t_qs,
            key=lambda q: (
                papers_by_id[q.paper_id].exam_year or 0 if q.paper_id in papers_by_id else 0,
                labels.get(q.paper_id, ""),
                q.sort_order,
            ),
        )
        steps = [
            PyqEvolutionStep(
                question_id=q.id,
                paper_id=q.paper_id,
                paper_label=labels.get(q.paper_id, "PYQ"),
                exam_year=papers_by_id[q.paper_id].exam_year if q.paper_id in papers_by_id else None,
                question_number=q.question_number,
                sub_label=q.sub_label,
                marks=q.marks,
                question_type=q.question_type,
                cognitive_level=q.cognitive_level,
                command_word=extract_command_word(q.question_text),
                question_text=q.question_text,
            )
            for q in ordered
        ]

        # Classify detected evolution pattern honestly from real signals
        marks_vals = [float(s.marks) for s in steps if s.marks is not None]
        cog_vals = [_COG_RANK.get(s.cognitive_level, 2) for s in steps]
        has_theory = any(s.question_type in _THEORY_TYPES for s in steps)
        has_applied = any(s.question_type in _APPLIED_TYPES for s in steps)
        has_combo = any(q_topic_counts.get(q.id, 1) >= 2 for q in ordered)
        num_sigs = [_normalized_without_numbers(s.question_text) for s in steps]
        num_var = any(
            num_sigs[i] == num_sigs[j]
            and steps[i].question_text.strip().lower() != steps[j].question_text.strip().lower()
            and "#" in num_sigs[i]
            for i in range(len(steps))
            for j in range(i + 1, len(steps))
        )

        marks_spread = (max(marks_vals) - min(marks_vals)) if len(marks_vals) >= 2 else 0.0
        cog_up = len(cog_vals) >= 2 and cog_vals[-1] > cog_vals[0]
        marks_up = len(marks_vals) >= 2 and marks_vals[-1] > marks_vals[0] and marks_spread >= 2.0

        if num_var:
            kind = "numerical_variation"
            summary = "Same problem structure appeared with changed numeric values across papers."
        elif cog_up and marks_up:
            kind = "depth_escalation"
            summary = f"Depth increased from {marks_vals[0]:g}M ({steps[0].cognitive_level}) to {marks_vals[-1]:g}M ({steps[-1].cognitive_level})."
        elif has_combo:
            kind = "concept_combination"
            summary = "This concept has been combined with another syllabus topic inside a compound question."
        elif has_theory and has_applied:
            kind = "format_shift"
            summary = "Asked in both theoretical and applied/problem-solving formats across papers."
        elif marks_spread >= 3.0:
            kind = "marks_shift"
            summary = f"Marks weightage shifted between {min(marks_vals):g}M and {max(marks_vals):g}M across exams."
        elif len({s.question_text.strip().lower() for s in steps}) == len(steps):
            kind = "reworded_repeat"
            summary = f"Same topic tested across {len(distinct_papers)} papers with different wording."
        else:
            kind = "recurring_concept"
            summary = f"Appeared across {len(distinct_papers)} distinct papers."

        t_obj = topics_by_id[tid]
        u_obj = units_by_id.get(t_obj.unit_id)
        chains.append(
            PyqEvolutionChainOut(
                topic_id=tid,
                topic_title=t_obj.title,
                unit_label=f"Unit {u_obj.unit_number}" if u_obj else None,
                pattern_kind=kind,  # type: ignore[arg-type]
                summary=summary,
                distinct_papers=len(distinct_papers),
                steps=steps,
            )
        )

    rank = {
        "depth_escalation": 0,
        "numerical_variation": 1,
        "format_shift": 2,
        "concept_combination": 3,
        "marks_shift": 4,
        "reworded_repeat": 5,
        "recurring_concept": 6,
    }
    chains.sort(key=lambda c: (rank.get(c.pattern_kind, 9), -c.distinct_papers))
    return chains


def analyze_setter_patterns(
    db: Session,
    *,
    subject_id: str | None = None,
    verified_only: bool = False,
) -> PyqSetterPatternsOut:
    pq = db.query(PyqPaper)
    qq = db.query(PyqQuestion).filter(PyqQuestion.review_status != "rejected")
    if subject_id:
        pq = pq.filter(PyqPaper.subject_id == subject_id)
        qq = qq.filter(PyqQuestion.subject_id == subject_id)
    if verified_only:
        qq = qq.filter(PyqQuestion.review_status == "verified")

    papers = pq.all()
    questions = qq.all()
    suff, note = classify_data_sufficiency(len(papers))

    if not questions:
        return PyqSetterPatternsOut(
            data_sufficiency=suff,  # type: ignore[arg-type]
            papers_analyzed=len(papers),
            questions_analyzed=0,
            note=note,
        )

    cmd_counts: Counter[str] = Counter()
    type_counts: Counter[str] = Counter()
    diff_counts: Counter[str] = Counter()
    cog_counts: Counter[str] = Counter()
    theory_n = 0
    applied_n = 0
    sections: set[str] = set()

    for q in questions:
        cw = extract_command_word(q.question_text)
        if cw:
            cmd_counts[cw] += 1
        type_counts[q.question_type] += 1
        diff_counts[q.difficulty] += 1
        cog_counts[q.cognitive_level] += 1
        if q.question_type in _THEORY_TYPES:
            theory_n += 1
        elif q.question_type in _APPLIED_TYPES:
            applied_n += 1
        if q.section and q.section.strip():
            sections.add(q.section.strip())

    denom = max(1, theory_n + applied_n)
    choice_papers = sum(1 for p in papers if p.instructions and _CHOICE_RE.search(p.instructions))

    # Frequently combined topic pairs (multi-topic compound questions)
    topics_by_id = {t.id: t.title for t in db.query(SyllabusTopic.id, SyllabusTopic.title).all()}
    papers_by_id = {p.id: p for p in papers}
    subjects_by_id = {s.id: s.name for s in db.query(Subject.id, Subject.name).all()}
    labels = build_paper_labels_map(papers, subjects_by_id)
    qt_map = load_question_topic_map(db, questions)

    pair_counts: Counter[tuple[str, str]] = Counter()
    pair_papers: dict[tuple[str, str], set[str]] = defaultdict(set)
    for q in questions:
        tids = sorted({r.topic_id for r in qt_map.get(q.id, []) if r.topic_id and r.topic_id in topics_by_id})
        if len(tids) >= 2:
            for a, b in combinations(tids, 2):
                pair_counts[(a, b)] += 1
                pair_papers[(a, b)].add(labels.get(q.paper_id, "PYQ"))

    combined_topics = [
        PyqTopicPairOut(
            topic_a_title=topics_by_id[a],
            topic_b_title=topics_by_id[b],
            co_occurrence_count=cnt,
            paper_labels=sorted(pair_papers[(a, b)]),
        )
        for (a, b), cnt in pair_counts.most_common(10)
    ]

    return PyqSetterPatternsOut(
        data_sufficiency=suff,  # type: ignore[arg-type]
        papers_analyzed=len(papers),
        questions_analyzed=len(questions),
        note=note,
        command_words=[{"word": w, "count": c} for w, c in cmd_counts.most_common(12)],
        question_types=[{"type": t, "label": t.replace("_", " ").title(), "count": c} for t, c in type_counts.most_common()],
        marks_buckets=compute_marks_buckets(questions),
        theory_pct=round((theory_n / denom) * 100, 1),
        numerical_applied_pct=round((applied_n / denom) * 100, 1),
        difficulty_distribution=[{"level": k, "count": v} for k, v in diff_counts.most_common()],
        cognitive_distribution=[{"level": k, "count": v} for k, v in cog_counts.most_common()],
        combined_topics=combined_topics,
        choice_pattern_papers=choice_papers,
        sections_seen=sorted(sections),
    )
