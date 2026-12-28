"""Student-first PYQ Exam Coach insight synthesizer.

Deterministic Python for all counts, multi-factor priority scoring, unit mark share
caveats, time-budget pacing math, evidence-backed examiner warnings, and actionable
data fixes. Zero subject-specific hardcoding. Works gracefully even with 1 paper!

Optional LLM layer (`generate_game_plan`) highlights key syllabus + paper topics
even from a single paper while strictly forbidding fabricated repeat/percentage stats.
"""
from __future__ import annotations

import json
import logging
import re
import time
from collections import Counter, defaultdict
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.ai.providers.openai_compat import complete_chat_text
from app.core.exceptions import NotFoundError
from app.core.secrets import SecretStore
from app.database.base import utc_now
from app.models.academic import Subject, SyllabusTopic, SyllabusUnit
from app.models.adaptive import KnowledgeGap
from app.models.document import Document, DocumentChunk
from app.models.pyq import (
    PyqAttempt,
    PyqInsightsCache,
    PyqPaper,
    PyqQuestion,
)
from app.schemas.pyq_coach import (
    CoachDataWarning,
    CoachExaminerWarning,
    CoachMarksDistribution,
    CoachMistakeFix,
    CoachPaperSummary,
    CoachPersonalCoaching,
    CoachStartHere,
    CoachTimeBudget,
    CoachTopicRecommendation,
    CoachUnitMarksItem,
    CoachWarningSource,
    GamePlanOut,
    GamePlanPick,
    NotesQuality,
    PyqCoachOut,
)
from app.services.chat_service import get_active_chat_provider, get_fallback_provider
from app.services.pyq import compute_data_hash
from app.services.pyq.analytics import load_question_topic_map
from app.services.pyq.choice_rules import analyze_paper_marks
from app.services.pyq.dedup import list_duplicate_pairs
from app.services.pyq.evolution import build_evolution_chains
from app.services.pyq.intelligence import verify_numeric_claims
from app.services.pyq.performance import MISTAKE_CATEGORIES, _attempt_score_pct
from app.services.pyq_parser_service import _parse_ai_json_response
from app.services.pyq_validator import _tokenize_topic, build_paper_labels_map
from app.services.usage_stats_service import estimate_tokens, record_usage_event

logger = logging.getLogger(__name__)

_CHOICE_RE = re.compile(r"\b(?:solve|attempt|answer)\s+any\b|\bor\b", re.IGNORECASE)
_MIN_SAFE_ATTEMPTS = 2
_MIN_SAFE_MASTERY = 75.0
_MIN_COACHING_ATTEMPTS = 3

_MISTAKE_ADVICE: dict[str, str] = {
    "conceptual": "Re-learn the underlying idea from your notes, then explain it aloud in 3 plain sentences before re-attempting.",
    "formula": "Build a one-page formula sheet and test yourself on writing each equation with variable meanings before solving.",
    "calculation": "Slow down on intermediate algebra/units — box every substituted value and do a 10-second sanity check at the end.",
    "incomplete_answer": "Match answer depth to marks: outline one clear point, step, or equation per mark before writing.",
    "missing_keywords": "Write answers with labeled headings and bold technical terms from your notes so graders spot points instantly.",
    "poor_presentation": "Use numbered steps, clean spacing, boxed final answers, and neat labeled diagrams where relevant.",
    "time_management": "Practice with the target timer inside Question Bank — stop stuck derivations after 2 minutes and outline the method instead.",
}


def _classify_notes_quality(files_count: int, chunks_count: int) -> NotesQuality:
    if chunks_count <= 0:
        return "missing"
    if files_count >= 2 and chunks_count >= 8:
        return "rich"
    if chunks_count >= 3:
        return "available"
    return "thin"


def _notes_label(quality: NotesQuality, files_count: int, chunks_count: int) -> str:
    if quality == "missing":
        return "No notes uploaded yet"
    f_lbl = f"{files_count} file" if files_count == 1 else f"{files_count} files"
    return f"Notes available ({f_lbl}, {chunks_count} excerpt{'s' if chunks_count != 1 else ''})" if quality != "thin" else f"Thin notes ({chunks_count} excerpt{'s' if chunks_count != 1 else ''})"


def _compute_resource_coverage(
    db: Session,
    *,
    subject_id: str | None,
    units: list[SyllabusUnit],
    topics: list[SyllabusTopic],
) -> tuple[dict[str, tuple[int, int]], dict[str, tuple[int, int]]]:
    """Returns `(topic_stats, unit_stats)` mapping id -> `(distinct_files, chunk_count)`.

    Strictly excludes `category in ('pyq', 'syllabus')` so past papers never masquerade as notes.
    """
    cq = (
        db.query(
            DocumentChunk.document_id,
            DocumentChunk.unit_id,
            DocumentChunk.topic_id,
            DocumentChunk.content,
        )
        .join(Document, Document.id == DocumentChunk.document_id)
        .filter(~Document.category.in_(["pyq", "syllabus"]))
    )
    if subject_id:
        cq = cq.filter(DocumentChunk.subject_id == subject_id)
    rows = cq.all()

    unit_docs: dict[str, set[str]] = defaultdict(set)
    unit_chunks: Counter[str] = Counter()
    topic_docs: dict[str, set[str]] = defaultdict(set)
    topic_chunks: Counter[str] = Counter()
    unit_text_pool: dict[str | None, list[tuple[str, str]]] = defaultdict(list)

    for doc_id, u_id, t_id, content in rows:
        if u_id:
            unit_docs[u_id].add(doc_id)
            unit_chunks[u_id] += 1
        if t_id:
            topic_docs[t_id].add(doc_id)
            topic_chunks[t_id] += 1
        if content:
            unit_text_pool[u_id].append((doc_id, content.lower()))

    all_pool = [item for lst in unit_text_pool.values() for item in lst]
    for t in topics:
        if topic_chunks[t.id] > 0:
            continue
        pool = unit_text_pool.get(t.unit_id, []) + unit_text_pool.get(None, [])
        if not pool:
            pool = all_pool
        toks = _tokenize_topic(t.title)
        if not toks or not pool:
            continue
        needed = max(1, min(2, len(toks)))
        for doc_id, low in pool:
            if sum(1 for w in toks if w in low) >= needed:
                topic_docs[t.id].add(doc_id)
                topic_chunks[t.id] += 1
                # Also credit unit if document wasn't explicitly unit-tagged
                if t.unit_id and unit_chunks[t.unit_id] == 0:
                    pass

    topic_stats = {t.id: (len(topic_docs[t.id]), int(topic_chunks[t.id])) for t in topics}
    unit_stats: dict[str, tuple[int, int]] = {}
    topics_by_unit: dict[str, list[SyllabusTopic]] = defaultdict(list)
    for t in topics:
        topics_by_unit[t.unit_id].append(t)
    for u in units:
        if unit_chunks[u.id] > 0:
            unit_stats[u.id] = (len(unit_docs[u.id]), int(unit_chunks[u.id]))
        else:
            # Roll up matched topic excerpts when notes weren't explicitly tagged to a unit_id
            u_docs: set[str] = set()
            u_cnt = 0
            for t in topics_by_unit.get(u.id, []):
                u_docs |= topic_docs[t.id]
                u_cnt += int(topic_chunks[t.id])
            unit_stats[u.id] = (len(u_docs), u_cnt)
    return topic_stats, unit_stats


def _paper_has_choice(paper: PyqPaper, paper_marks_sum: float) -> bool:
    if paper.instructions and _CHOICE_RE.search(paper.instructions):
        return True
    if paper.total_marks and paper.total_marks > 0 and paper_marks_sum > paper.total_marks * 1.15:
        return True
    return False


def build_pyq_coach(
    db: Session,
    *,
    subject_id: str | None = None,
) -> PyqCoachOut:
    pq = db.query(PyqPaper)
    qq = db.query(PyqQuestion).filter(PyqQuestion.review_status != "rejected")
    uq = db.query(SyllabusUnit)
    tq = db.query(SyllabusTopic)
    gq = db.query(KnowledgeGap).filter(KnowledgeGap.status == "open")

    subject_name: str | None = None
    days_until_exam: int | None = None
    if subject_id:
        subj = db.query(Subject).filter(Subject.id == subject_id).first()
        if subj:
            subject_name = subj.name
            if subj.exam_date:
                try:
                    raw_ed = subj.exam_date
                    if isinstance(raw_ed, str):
                        ex_d = date.fromisoformat(raw_ed.strip()[:10])
                    else:
                        ex_d = raw_ed.date() if hasattr(raw_ed, "date") else raw_ed
                    if isinstance(ex_d, date):
                        days_until_exam = (ex_d - date.today()).days
                except ValueError:
                    days_until_exam = None
        pq = pq.filter(PyqPaper.subject_id == subject_id)
        qq = qq.filter(PyqQuestion.subject_id == subject_id)
        uq = uq.filter(SyllabusUnit.subject_id == subject_id)
        tq = tq.filter(SyllabusTopic.subject_id == subject_id)
        gq = gq.filter(KnowledgeGap.subject_id == subject_id)

    papers = pq.order_by(PyqPaper.exam_year.desc(), PyqPaper.created_at.desc()).all()
    questions = qq.all()
    units = uq.order_by(SyllabusUnit.unit_number).all()
    topics = tq.order_by(SyllabusTopic.sort_order).all()
    open_gaps = gq.all()

    papers_count = len(papers)
    single_paper = papers_count == 1
    papers_by_id = {p.id: p for p in papers}
    units_by_id = {u.id: u for u in units}
    topics_by_id = {t.id: t for t in topics}
    sids = {p.subject_id for p in papers}
    subjects_by_id = {s.id: s.name for s in db.query(Subject.id, Subject.name).filter(Subject.id.in_(sids)).all()} if sids else {}
    paper_labels = build_paper_labels_map(papers, subjects_by_id)
    qt_map = load_question_topic_map(db, questions)
    topic_parent = {t.id: t.parent_topic_id for t in topics}

    # --- Repeats (only meaningful on >= 2 papers) ---
    duplicates = list_duplicate_pairs(db, subject_id=subject_id) if papers_count >= 2 else []

    # --- Paper target minutes/mark lookup (for Practice Drawer + coaching) ---
    qs_by_paper: dict[str, list[PyqQuestion]] = defaultdict(list)
    for q in questions:
        qs_by_paper[q.paper_id].append(q)

    target_mpm_by_paper: dict[str, float] = {}
    has_any_choice = False
    for p in papers:
        p_qs = qs_by_paper.get(p.id, [])
        m_info = analyze_paper_marks(
            p_qs,
            total_marks=p.total_marks,
            instructions=p.instructions,
        )
        if m_info.has_optional_choices or (p.total_marks and p.total_marks > 0 and m_info.printed_marks_sum > p.total_marks * 1.05):
            has_any_choice = True
        if p.duration_minutes and p.total_marks and p.duration_minutes > 0 and p.total_marks > 0:
            target_mpm_by_paper[p.id] = round(float(p.duration_minutes) / float(p.total_marks), 2)

    # --- Attempts & Mastery ---
    q_by_id = {q.id: q for q in questions}
    qids = list(q_by_id.keys())
    attempts = (
        db.query(PyqAttempt)
        .filter(PyqAttempt.question_id.in_(qids))
        .order_by(PyqAttempt.attempted_at.asc())
        .all()
        if qids
        else []
    )

    topic_scores: dict[str, list[float]] = defaultdict(list)
    topic_attempts_cnt: Counter[str] = Counter()
    topic_mistakes: dict[str, Counter[str]] = defaultdict(Counter)
    mistake_counts: Counter[str] = Counter()
    mistake_topics: dict[str, set[str]] = defaultdict(set)
    all_scores: list[float] = []
    timed_seconds_sum = 0.0
    timed_marks_sum = 0.0
    timed_attempts_cnt = 0

    for att in attempts:
        q = q_by_id.get(att.question_id)
        if not q:
            continue
        sc = _attempt_score_pct(att, q)
        all_scores.append(sc)
        denom = att.max_marks if (att.max_marks and att.max_marks > 0) else q.marks
        if att.time_taken_seconds and att.time_taken_seconds > 0 and denom and denom > 0:
            timed_seconds_sum += float(att.time_taken_seconds)
            timed_marks_sum += float(denom)
            timed_attempts_cnt += 1
        if att.mistake_category and att.mistake_category in MISTAKE_CATEGORIES:
            mistake_counts[att.mistake_category] += 1

        m_rows = qt_map.get(q.id, [])
        tids: set[str] = set()
        if m_rows:
            for r in m_rows:
                if r.topic_id:
                    tids.add(r.topic_id)
        elif q.topic_id:
            tids.add(q.topic_id)
        for tid in list(tids):
            par = topic_parent.get(tid)
            if par:
                tids.add(par)
        for tid in tids:
            topic_scores[tid].append(sc)
            topic_attempts_cnt[tid] += 1
            if att.mistake_category and att.mistake_category in MISTAKE_CATEGORIES:
                topic_mistakes[tid][att.mistake_category] += 1
                if tid in topics_by_id:
                    mistake_topics[att.mistake_category].add(topics_by_id[tid].title)

    # --- 1. Actionable Data Warnings (QUIET when clean!) ---
    data_warnings: list[CoachDataWarning] = []
    for p in papers:
        p_lbl = paper_labels.get(p.id, p.title)
        if p.exam_year is None:
            data_warnings.append(
                CoachDataWarning(
                    code="missing_exam_year",
                    severity="high",
                    message=f"{p_lbl} is missing its exam year (needed to order exams accurately).",
                    action_label="Set year",
                    paper_id=p.id,
                    fix_kind="edit_paper",
                )
            )
        if p.completeness_score is not None and p.completeness_score < 80:
            try:
                c_issues = json.loads(p.completeness_issues_json or "[]")
            except Exception:
                c_issues = []
            skipped = next((m for m in c_issues if "skipped" in str(m).lower() or "fall short" in str(m).lower()), None)
            if skipped:
                data_warnings.append(
                    CoachDataWarning(
                        code="incomplete_paper",
                        severity="high",
                        message=f"{p_lbl}: {skipped}",
                        action_label="Inspect paper",
                        paper_id=p.id,
                        fix_kind="edit_paper",
                    )
                )

    for q in questions:
        try:
            fwarns = json.loads(q.field_warnings_json or "[]")
        except Exception:
            fwarns = []
        important_warns = [w for w in fwarns if w in ("missing_marks", "unbalanced_math", "very_short_text", "possible_orphan_subpart")]
        if q.review_status == "flagged" or important_warns:
            p_lbl = paper_labels.get(q.paper_id, "PYQ")
            label_part = f"{p_lbl} · {q.question_number}{q.sub_label or ''}"
            reason = "Flagged for review" if q.review_status == "flagged" else important_warns[0].replace("_", " ")
            data_warnings.append(
                CoachDataWarning(
                    code=important_warns[0] if important_warns else "flagged",
                    severity="medium" if q.review_status != "flagged" else "high",
                    message=f"{label_part}: {reason}.",
                    action_label="Fix issue",
                    paper_id=q.paper_id,
                    question_id=q.id,
                    fix_kind="fix_question",
                )
            )
    # Keep warnings crisp (highest severity first)
    sev_rank = {"high": 0, "medium": 1, "low": 2}
    data_warnings.sort(key=lambda w: sev_rank.get(w.severity, 9))
    data_warnings = data_warnings[:8]

    # --- Resource Coverage & Quality ---
    topic_res_stats, unit_res_stats = _compute_resource_coverage(
        db, subject_id=subject_id, units=units, topics=topics
    )

    # --- Per-Topic & Per-Unit Marks Aggregation ---
    total_assessed_marks = sum(float(q.marks or 0.0) for q in questions)
    topic_marks: dict[str, float] = defaultdict(float)
    topic_papers: dict[str, set[str]] = defaultdict(set)
    topic_apps: Counter[str] = Counter()
    unit_marks: dict[str, float] = defaultdict(float)
    unit_q_cnt: Counter[str] = Counter()
    unit_papers: dict[str, set[str]] = defaultdict(set)
    unmapped_qs = 0

    for q in questions:
        m_rows = qt_map.get(q.id, [])
        tids_hit: set[str] = set()
        uids_hit: set[str] = set()
        if m_rows:
            for r in m_rows:
                if r.topic_id:
                    tids_hit.add(r.topic_id)
                if r.unit_id:
                    uids_hit.add(r.unit_id)
        else:
            if q.topic_id:
                tids_hit.add(q.topic_id)
            if q.unit_id:
                uids_hit.add(q.unit_id)

        for tid in list(tids_hit):
            par = topic_parent.get(tid)
            if par:
                tids_hit.add(par)
            t_obj = topics_by_id.get(tid)
            if t_obj and t_obj.unit_id:
                uids_hit.add(t_obj.unit_id)

        if not uids_hit:
            unmapped_qs += 1
        qm = float(q.marks or 0.0)
        # Split credit evenly across units when a single compound question spans multiple units
        unit_share_m = (qm / len(uids_hit)) if uids_hit else 0.0
        for uid in uids_hit:
            if uid in units_by_id:
                unit_marks[uid] += unit_share_m
                unit_q_cnt[uid] += 1
                unit_papers[uid].add(q.paper_id)

        topic_share_m = (qm / len(tids_hit)) if tids_hit else 0.0
        for tid in tids_hit:
            topic_marks[tid] += topic_share_m
            topic_papers[tid].add(q.paper_id)
            topic_apps[tid] += 1

    # --- 2. Start Here (Multi-factor intelligent ranking) ---
    gap_tids = {g.topic_id for g in open_gaps if g.topic_id}
    top_level_topics = [t for t in topics if t.parent_topic_id is None] or topics
    exam_urgent = days_until_exam is not None and 0 <= days_until_exam <= 7

    must_master: list[CoachTopicRecommendation] = []
    blind_spots: list[CoachTopicRecommendation] = []
    already_safe: list[CoachTopicRecommendation] = []

    for t in top_level_topics:
        u_obj = units_by_id.get(t.unit_id)
        u_label = f"Unit {u_obj.unit_number}: {u_obj.title}" if u_obj else None
        p_seen = len(topic_papers.get(t.id, set()))
        m_tot = round(topic_marks.get(t.id, 0.0), 1)
        m_share = round((m_tot / total_assessed_marks) * 100, 1) if total_assessed_marks > 0 else 0.0
        att_cnt = int(topic_attempts_cnt.get(t.id, 0))
        mastery = round(sum(topic_scores[t.id]) / len(topic_scores[t.id]), 1) if topic_scores.get(t.id) else None
        dom_cat = topic_mistakes[t.id].most_common(1)[0][0] if topic_mistakes.get(t.id) else None
        dom_lbl = MISTAKE_CATEGORIES.get(dom_cat) if dom_cat else None
        f_cnt, c_cnt = topic_res_stats.get(t.id, (0, 0))
        n_qual = _classify_notes_quality(f_cnt, c_cnt)
        is_untested = topic_apps[t.id] == 0
        has_gap = t.id in gap_tids

        # Multi-factor priority score (never just raw frequency!)
        score = 22.0
        reasons: list[str] = []

        if p_seen > 0:
            if papers_count >= 2:
                freq_pts = (p_seen / papers_count) * 32.0
                score += freq_pts
                reasons.append(f"Appeared in {p_seen} of {papers_count} papers")
            else:
                score += 18.0
                reasons.append("Appeared in your uploaded paper")
            if m_tot > 0:
                score += min(24.0, m_share * 1.4)
                reasons.append(f"Marks weight: {m_tot:g}M ({m_share:g}% of assessed marks)")
        else:
            reasons.append("In official syllabus (not yet seen in uploaded papers)")

        if mastery is not None:
            if mastery < 50:
                score += 24.0
                reasons.append(f"Practice accuracy: {mastery:g}% ({att_cnt} attempt{'s' if att_cnt != 1 else ''})")
            elif mastery < _MIN_SAFE_MASTERY:
                score += 10.0
                reasons.append(f"Practice accuracy: {mastery:g}% ({att_cnt} attempt{'s' if att_cnt != 1 else ''})")
            else:
                score -= 22.0
                reasons.append(f"Practice accuracy: {mastery:g}% ({att_cnt} attempt{'s' if att_cnt != 1 else ''})")
        elif p_seen > 0:
            reasons.append("Not practiced yet")

        if has_gap:
            score += 14.0
            reasons.append("Open weak spot from your study history")

        if n_qual == "missing":
            score += 8.0
            reasons.append("No study notes uploaded for this topic")
        elif n_qual == "thin":
            score += 4.0
            reasons.append(_notes_label(n_qual, f_cnt, c_cnt))
        else:
            reasons.append(_notes_label(n_qual, f_cnt, c_cnt))

        if exam_urgent and p_seen > 0 and (mastery is None or mastery < _MIN_SAFE_MASTERY):
            score += 6.0
            reasons.append(f"Exam in {days_until_exam} day{'s' if days_until_exam != 1 else ''}")

        prio_int = int(max(5, min(100, round(score))))

        # STRICT bucket rules:
        # Already Safe ONLY with sufficient practice evidence (never just "unattempted recently"!)
        if att_cnt >= _MIN_SAFE_ATTEMPTS and mastery is not None and mastery >= _MIN_SAFE_MASTERY and not has_gap:
            bucket = "already_safe"
            action = "Quick skim only — spend time on weaker topics."
        elif (p_seen > 0 and (m_share >= 4.0 or p_seen >= 2 or has_gap or (mastery is not None and mastery < 65))) or (
            papers_count == 1 and p_seen > 0
        ):
            bucket = "must_master"
            if n_qual == "missing":
                action = "Upload notes first, then practice its past questions."
            elif dom_lbl:
                action = f"Fix {dom_lbl.lower()} and re-solve its PYQs."
            elif mastery is None:
                action = "Study notes, then practice its past questions."
            else:
                action = "Revise weak points and re-attempt its PYQs."
        else:
            bucket = "blind_spot"
            if p_seen > 0 and n_qual == "missing":
                action = "Add notes for this tested topic so you have grounded material."
            elif is_untested and n_qual == "missing":
                action = "Add reference notes and review core concepts — don't leave a syllabus blind spot."
            else:
                action = "Skim the fundamentals and solve 1–2 practice questions for safety."

        rec = CoachTopicRecommendation(
            topic_id=t.id,
            topic_title=t.title,
            unit_id=t.unit_id,
            unit_label=u_label,
            bucket=bucket,  # type: ignore[arg-type]
            priority_score=prio_int,
            papers_seen=p_seen,
            papers_analyzed=papers_count,
            marks_total=m_tot,
            marks_share_pct=m_share,
            attempt_count=att_cnt,
            mastery_pct=mastery,
            dominant_mistake=dom_lbl,
            notes_quality=n_qual,
            notes_files_count=f_cnt,
            notes_chunks_count=c_cnt,
            is_untested_syllabus=is_untested,
            has_open_gap=has_gap,
            reasons=reasons[:5],
            recommended_action=action,
        )
        if bucket == "must_master":
            must_master.append(rec)
        elif bucket == "already_safe":
            already_safe.append(rec)
        else:
            blind_spots.append(rec)

    must_master.sort(key=lambda r: (-r.priority_score, -r.marks_total))
    blind_spots.sort(key=lambda r: (0 if (r.papers_seen > 0 and r.notes_quality == "missing") else 1 if r.notes_quality == "missing" else 2, -r.priority_score))
    already_safe.sort(key=lambda r: (-(r.mastery_pct or 0), -r.attempt_count))

    # --- 3. Where the Marks Live (honest, non-guarantee wording!) ---
    unit_items: list[CoachUnitMarksItem] = []
    for u in units:
        u_m = round(unit_marks.get(u.id, 0.0), 1)
        u_share = round((u_m / total_assessed_marks) * 100, 1) if total_assessed_marks > 0 else 0.0
        uf, uc = unit_res_stats.get(u.id, (0, 0))
        unit_items.append(
            CoachUnitMarksItem(
                unit_id=u.id,
                unit_label=f"Unit {u.unit_number}: {u.title}",
                marks_total=u_m,
                marks_share_pct=u_share,
                question_count=int(unit_q_cnt.get(u.id, 0)),
                papers_with_unit=len(unit_papers.get(u.id, set())),
                notes_quality=_classify_notes_quality(uf, uc),
                notes_files_count=uf,
                notes_chunks_count=uc,
            )
        )
    unit_items.sort(key=lambda x: (-x.marks_share_pct, -x.question_count))

    mapping_pct = round(((len(questions) - unmapped_qs) / max(1, len(questions))) * 100, 1) if questions else 100.0
    top_two = [u for u in unit_items if u.marks_share_pct > 0][:2]
    if total_assessed_marks <= 0 or not top_two:
        ml_headline = "Map questions to syllabus units and add marks to see how assessed marks distribute across units."
    elif len(top_two) >= 2:
        comb_pct = round(top_two[0].marks_share_pct + top_two[1].marks_share_pct)
        u0 = top_two[0].unit_label.split(":")[0]
        u1 = top_two[1].unit_label.split(":")[0]
        p_txt = "1 uploaded paper" if papers_count == 1 else f"{papers_count} uploaded papers"
        ml_headline = f"{u0} + {u1} accounted for approximately {comb_pct}% of assessed marks across {p_txt}."
    else:
        u0 = top_two[0].unit_label.split(":")[0]
        p_txt = "1 uploaded paper" if papers_count == 1 else f"{papers_count} uploaded papers"
        ml_headline = f"{u0} accounted for approximately {round(top_two[0].marks_share_pct)}% of assessed marks across {p_txt}."

    choice_note = (
        "Optional / choice questions were detected — actual marks you can earn per unit may differ from historical assessed marks."
        if has_any_choice
        else None
    )
    marks_live = CoachMarksDistribution(
        headline=ml_headline,
        papers_analyzed=papers_count,
        total_assessed_marks=round(total_assessed_marks, 1),
        has_optional_choice=has_any_choice,
        choice_note=choice_note,
        mapping_completeness_pct=mapping_pct,
        unmapped_questions_count=unmapped_qs,
        units=unit_items,
    )

    # --- 4. Evidence-Backed Examiner Warnings (NO warnings without evidence!) ---
    examiner_warnings: list[CoachExaminerWarning] = []
    if papers_count >= 2:
        chains = build_evolution_chains(db, subject_id=subject_id)
        for ch in chains:
            if ch.pattern_kind not in ("depth_escalation", "numerical_variation", "format_shift", "concept_combination"):
                continue
            if ch.pattern_kind != "concept_combination" and ch.distinct_papers < 2:
                continue
            t_obj = topics_by_id.get(ch.topic_id)
            if ch.pattern_kind == "depth_escalation":
                title = f"Depth escalation on {ch.topic_title}"
                explanation = (
                    f"{ch.topic_title} shifted from a lower-depth question to a higher-mark or higher-complexity question across {ch.distinct_papers} papers."
                )
                advice = "Don't stop at a short definition — prepare both the core concept and full derivation/application steps."
            elif ch.pattern_kind == "numerical_variation":
                title = f"Recurring numerical pattern: {ch.topic_title}"
                explanation = (
                    f"The same problem structure appeared in {ch.distinct_papers} papers with changed numeric values."
                )
                advice = "Master the step-by-step solving template, then drill a fresh numerical variation."
            elif ch.pattern_kind == "format_shift":
                title = f"Format shift on {ch.topic_title}"
                explanation = (
                    f"{ch.topic_title} was tested in both theoretical and applied/problem-solving formats across papers."
                )
                advice = "Prepare both a concise conceptual explanation and at least one worked problem."
            else:
                title = f"Combined concept question involving {ch.topic_title}"
                explanation = "This topic was paired with another syllabus concept inside a single compound exam question."
                advice = "Revise linked topics together so you don't stall on multi-part questions."

            sources = [
                CoachWarningSource(
                    question_id=s.question_id,
                    paper_id=s.paper_id,
                    paper_label=s.paper_label,
                    question_number=s.question_number,
                    sub_label=s.sub_label,
                    marks=s.marks,
                    cognitive_level=s.cognitive_level,
                    question_type=s.question_type,
                    question_text=s.question_text,
                )
                for s in ch.steps[:4]
            ]
            examiner_warnings.append(
                CoachExaminerWarning(
                    id=f"{ch.pattern_kind}:{ch.topic_id}",
                    kind=ch.pattern_kind,  # type: ignore[arg-type]
                    title=title,
                    explanation=explanation,
                    advice=advice,
                    topic_id=ch.topic_id,
                    topic_title=ch.topic_title,
                    unit_id=t_obj.unit_id if t_obj else None,
                    sources=sources,
                )
            )
    else:
        # Even with 1 paper: only emit concept_combination if a REAL multi-topic question exists!
        for q in questions:
            m_rows = qt_map.get(q.id, [])
            distinct_tids = sorted({r.topic_id for r in m_rows if r.topic_id and r.topic_id in topics_by_id})
            if len(distinct_tids) >= 2:
                names = [topics_by_id[tid].title for tid in distinct_tids[:2]]
                p_lbl = paper_labels.get(q.paper_id, "PYQ")
                examiner_warnings.append(
                    CoachExaminerWarning(
                        id=f"concept_combination:{q.id}",
                        kind="concept_combination",
                        title=f"Combined concept question: {names[0]} + {names[1]}",
                        explanation=f"{p_lbl} · {q.question_number}{q.sub_label or ''} combines multiple syllabus topics inside one question.",
                        advice="Revise these topics together so you can connect concepts smoothly in multi-part answers.",
                        topic_id=distinct_tids[0],
                        topic_title=names[0],
                        unit_id=topics_by_id[distinct_tids[0]].unit_id,
                        sources=[
                            CoachWarningSource(
                                question_id=q.id,
                                paper_id=q.paper_id,
                                paper_label=p_lbl,
                                question_number=q.question_number,
                                sub_label=q.sub_label,
                                marks=q.marks,
                                cognitive_level=q.cognitive_level,
                                question_type=q.question_type,
                                question_text=q.question_text,
                            )
                        ],
                    )
                )
                if len(examiner_warnings) >= 4:
                    break
    examiner_warnings = examiner_warnings[:8]

    # --- 5. Personal Coaching & Time Budget (strict evidence gates!) ---
    paper_with_timing = next(
        (p for p in papers if p.duration_minutes and p.total_marks and p.duration_minutes > 0 and p.total_marks > 0),
        None,
    )
    raw_mpm: float | None = None
    rec_mpm: float | None = None
    paper_ref: str | None = None
    tb_caveat: str | None = None
    if paper_with_timing:
        dur = float(paper_with_timing.duration_minutes or 0)
        tot = float(paper_with_timing.total_marks or 1)
        raw_mpm = round(dur / tot, 2)
        # Keep realistic 10-min reading/selection buffer only on papers >= 60 minutes
        effective_dur = max(dur - 10.0, dur * 0.85) if dur >= 60 else dur
        rec_mpm = round(effective_dur / tot, 2)
        paper_ref = f"{paper_labels.get(paper_with_timing.id, paper_with_timing.title)} ({int(dur)} min / {tot:g}M)"
        caveats = ["Assumes ~10 min reading/checking time buffer"] if dur >= 60 else []
        if has_any_choice:
            caveats.append("optional questions affect exact pacing")
        tb_caveat = "; ".join(caveats) + "." if caveats else None

    pacing_unlocked = timed_attempts_cnt >= _MIN_COACHING_ATTEMPTS and timed_marks_sum > 0
    actual_mpm: float | None = None
    delta_mpm: float | None = None
    pacing_feedback: str | None = None
    if pacing_unlocked:
        actual_mpm = round((timed_seconds_sum / 60.0) / timed_marks_sum, 2)
        if rec_mpm is not None:
            delta_mpm = round(actual_mpm - rec_mpm, 2)
            if delta_mpm > 0.5:
                pacing_feedback = f"You average {actual_mpm:g} min/mark vs. {rec_mpm:g} target ({delta_mpm:g} min/mark slower). Practice writing tighter, structured steps."
            elif delta_mpm < -0.5:
                pacing_feedback = f"You average {actual_mpm:g} min/mark vs. {rec_mpm:g} target ({abs(delta_mpm):g} min/mark faster). Use the spare time to double-check steps and units."
            else:
                pacing_feedback = f"Your pacing ({actual_mpm:g} min/mark) is right on target (~{rec_mpm:g} min/mark)."
        else:
            pacing_feedback = f"You average {actual_mpm:g} min/mark across {timed_attempts_cnt} timed attempts. Add paper duration & total marks to compare against exam pace."

    coaching_unlocked = len(attempts) >= _MIN_COACHING_ATTEMPTS
    mark_leaks: list[CoachMistakeFix] = []
    if coaching_unlocked:
        for cat, cnt in mistake_counts.most_common(4):
            mark_leaks.append(
                CoachMistakeFix(
                    category=cat,
                    label=MISTAKE_CATEGORIES[cat],
                    count=cnt,
                    advice=_MISTAKE_ADVICE.get(cat, "Review missed questions and retry without notes."),
                    affected_topics=sorted(mistake_topics.get(cat, set()))[:3],
                )
            )
    avg_score = round(sum(all_scores) / len(all_scores), 1) if all_scores else None
    remaining = max(0, _MIN_COACHING_ATTEMPTS - len(attempts))
    unlock_msg = (
        f"Unlocked from {len(attempts)} practice attempts."
        if coaching_unlocked
        else f"Log {remaining} more practice attempt{'s' if remaining != 1 else ''} in Question Bank to unlock pacing and mark-leak coaching."
    )

    coaching = CoachPersonalCoaching(
        total_attempts=len(attempts),
        min_attempts_required=_MIN_COACHING_ATTEMPTS,
        coaching_unlocked=coaching_unlocked,
        unlock_message=unlock_msg,
        avg_score_pct=avg_score,
        time_budget=CoachTimeBudget(
            has_paper_timing=paper_with_timing is not None,
            recommended_minutes_per_mark=rec_mpm,
            raw_minutes_per_mark=raw_mpm,
            paper_reference=paper_ref,
            caveat=tb_caveat,
            timed_attempts_count=timed_attempts_cnt,
            min_attempts_required=_MIN_COACHING_ATTEMPTS,
            pacing_unlocked=pacing_unlocked,
            actual_avg_minutes_per_mark=actual_mpm,
            delta_minutes_per_mark=delta_mpm,
            pacing_feedback=pacing_feedback,
        ),
        mark_leaks=mark_leaks,
    )

    # --- Calm Summary Line ---
    p_word = "paper" if papers_count == 1 else "papers"
    q_word = "question" if len(questions) == 1 else "questions"
    parts = [f"Based on {papers_count} {p_word} ({len(questions)} {q_word})"]
    if blind_spots:
        parts.append(f"{len(blind_spots)} blind spot{'s' if len(blind_spots) != 1 else ''}")
    if papers_count >= 2:
        parts.append(f"{len(duplicates)} repeat{'s' if len(duplicates) != 1 else ''}")
    if days_until_exam is not None and days_until_exam >= 0:
        parts.append(f"{days_until_exam} day{'s' if days_until_exam != 1 else ''} to exam")
    summary_line = " · ".join(parts)

    repetition_note = (
        "You have 1 paper uploaded — repeat detection unlocks with a 2nd paper, while Study Plan, Marks Share, and the 1-Minute Game Plan work right now."
        if single_paper
        else None
    )

    return PyqCoachOut(
        subject_id=subject_id,
        subject_name=subject_name,
        summary=CoachPaperSummary(
            papers_count=papers_count,
            questions_count=len(questions),
            repeats_count=len(duplicates),
            days_until_exam=days_until_exam,
            single_paper_mode=single_paper,
            summary_line=summary_line,
            repetition_note=repetition_note,
        ),
        data_warnings=data_warnings,
        start_here=CoachStartHere(
            must_master=must_master[:8],
            blind_spots=blind_spots[:10],
            already_safe=already_safe[:8],
        ),
        marks_live=marks_live,
        examiner_warnings=examiner_warnings,
        coaching=coaching,
        target_minutes_per_mark_by_paper=target_mpm_by_paper,
    )


def _offline_game_plan(coach: PyqCoachOut, subject_name: str) -> tuple[str, list[str], list[GamePlanPick], list[str]]:
    order: list[str] = []
    picks: list[GamePlanPick] = []
    for item in coach.start_here.must_master[:4]:
        order.append(f"{item.topic_title} — {item.recommended_action}")
        picks.append(
            GamePlanPick(
                topic=item.topic_title,
                why_it_matters=item.reasons[0] if item.reasons else "High preparation priority.",
                source_basis="weak_spot" if item.has_open_gap else "pyq_and_syllabus",
                action_tip=item.recommended_action,
            )
        )
    if not picks:
        for item in coach.start_here.blind_spots[:4]:
            order.append(f"{item.topic_title} — {item.recommended_action}")
            picks.append(
                GamePlanPick(
                    topic=item.topic_title,
                    why_it_matters=item.reasons[0] if item.reasons else "Core syllabus blind spot.",
                    source_basis="blind_spot",
                    action_tip=item.recommended_action,
                )
            )
    watch_outs = [w.explanation for w in coach.examiner_warnings[:3]]
    if coach.summary.single_paper_mode:
        watch_outs.insert(0, "Only 1 paper uploaded — focus on mastering these core syllabus concepts rather than guessing repeats.")
    headline = (
        f"Start tonight with {picks[0].topic} ({subject_name})."
        if picks
        else f"Import syllabus and past papers for {subject_name} to build a 1-minute game plan."
    )
    return headline, order, picks, watch_outs[:4]


async def generate_game_plan(
    db: Session,
    *,
    subject_id: str,
    secret_store: SecretStore,
    force_refresh: bool = False,
) -> GamePlanOut:
    """Optional 1-Minute Game Plan powered by LLM intelligence (works even on 1 paper!).

    Identifies important syllabus + paper concepts honestly without inventing repeat statistics.
    """
    subj = db.query(Subject).filter(Subject.id == subject_id).first()
    if not subj:
        raise NotFoundError("Subject", subject_id)

    coach = build_pyq_coach(db, subject_id=subject_id)
    syllabus_topics = (
        db.query(SyllabusTopic.title, SyllabusTopic.parent_topic_id)
        .filter(SyllabusTopic.subject_id == subject_id)
        .all()
    )
    top_syllabus = [t[0] for t in syllabus_topics if t[1] is None][:35]

    snapshot: dict[str, Any] = {
        "subject": subj.name,
        "papers_count": coach.summary.papers_count,
        "questions_count": coach.summary.questions_count,
        "single_paper_mode": coach.summary.single_paper_mode,
        "days_until_exam": coach.summary.days_until_exam,
        "must_master": [
            {
                "topic": x.topic_title,
                "papers_seen": x.papers_seen,
                "marks_total": x.marks_total,
                "mastery_pct": x.mastery_pct,
                "notes": x.notes_quality,
            }
            for x in coach.start_here.must_master[:8]
        ],
        "blind_spots": [
            {"topic": x.topic_title, "untested": x.is_untested_syllabus, "notes": x.notes_quality}
            for x in coach.start_here.blind_spots[:10]
        ],
        "all_syllabus_topics": top_syllabus,
        "marks_live_headline": coach.marks_live.headline,
        "examiner_warnings": [w.title for w in coach.examiner_warnings[:5]],
    }
    data_hash = "gp_" + compute_data_hash(snapshot)[:28]

    if not force_refresh:
        cached = (
            db.query(PyqInsightsCache)
            .filter(PyqInsightsCache.subject_id == subject_id, PyqInsightsCache.data_hash == data_hash)
            .order_by(PyqInsightsCache.created_at.desc())
            .first()
        )
        if cached:
            try:
                body = json.loads(cached.summary_json)
                unv = json.loads(cached.unverified_numbers_json or "[]")
                return GamePlanOut(
                    subject_id=subject_id,
                    model_used=cached.model_used,
                    cached=True,
                    single_paper_mode=coach.summary.single_paper_mode,
                    verified_claims_ok=bool(cached.verified_claims_ok),
                    unverified_numbers=unv if isinstance(unv, list) else [],
                    headline=str(body.get("headline") or ""),
                    tonight_order=body.get("tonight_order") or [],
                    important_topics=[GamePlanPick(**p) for p in (body.get("important_topics") or [])],
                    watch_outs=body.get("watch_outs") or [],
                    generated_at=cached.created_at,
                )
            except Exception:
                pass

    headline, order, picks, watch_outs = _offline_game_plan(coach, subj.name)
    model_used = "local_coach"
    claims_ok = True
    unverified: list[str] = []

    chat_p = get_active_chat_provider(db)
    fb_p = get_fallback_provider(db, "chat", exclude_id=chat_p.id if chat_p else None)
    attempts = [(p, p.chat_model) for p in (chat_p, fb_p) if p is not None and p.chat_model]

    if attempts and (coach.summary.questions_count > 0 or top_syllabus):
        prompt = (
            "You are a concise, practical university exam coach helping a student prepare efficiently.\n"
            "RULES:\n"
            "1. Give a crisp, high-signal 1-minute study game plan using the syllabus + exam snapshot below.\n"
            "2. Even if `single_paper_mode` is true (only 1 paper uploaded), use your academic judgment to pick the most foundational/important topics across the syllabus and paper — mark those inferred purely from syllabus importance as `source_basis: \"syllabus_inference\"`.\n"
            "3. NEVER invent repeat counts, percentages, marks, or paper counts not present in the snapshot.\n"
            "4. Keep every bullet short, direct, and genuinely helpful to a stressed student.\n\n"
            "Return strict JSON only:\n"
            '{"headline": "one encouraging, concrete sentence",'
            '"tonight_order": ["step 1", "step 2", "step 3"],'
            '"important_topics": [{"topic": "...", "why_it_matters": "...", "source_basis": "pyq_and_syllabus|syllabus_inference|weak_spot|blind_spot", "action_tip": "..."}],'
            '"watch_outs": ["short warning"]}\n\n'
            f"Snapshot JSON:\n{json.dumps(snapshot, ensure_ascii=False)}"
        )
        t0 = time.monotonic()
        usage_out: dict[str, Any] = {}
        raw = ""
        used_p, used_m = attempts[0]
        for p, m in attempts:
            try:
                key = secret_store.decrypt(p.encrypted_api_key)
                usage_out.clear()
                raw = await complete_chat_text(
                    base_url=p.base_url,
                    api_key=key,
                    provider_type=p.provider_type,
                    model=str(m),
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.2,
                    max_tokens=1100,
                    timeout_seconds=60,
                    usage_out=usage_out,
                )
                used_p, used_m = p, m
                break
            except Exception as exc:
                logger.warning("Game plan LLM call failed (%s): %s", m, exc)
        if raw:
            dur_ms = int((time.monotonic() - t0) * 1000)
            inp_tok = int(usage_out.get("prompt_tokens") or estimate_tokens(prompt))
            out_tok = int(usage_out.get("completion_tokens") or estimate_tokens(raw))
            record_usage_event(
                db,
                purpose="pyq_game_plan",
                provider_name=used_p.name,
                model=str(used_m),
                is_local=bool(used_p.is_local),
                subject_id=subject_id,
                input_tokens=inp_tok,
                output_tokens=out_tok,
                total_tokens=int(usage_out.get("total_tokens") or (inp_tok + out_tok)),
                tokens_estimated=not bool(usage_out.get("prompt_tokens")),
                duration_ms=dur_ms,
                commit=True,
            )
            try:
                parsed = _parse_ai_json_response(raw)
                cand_h = str(parsed.get("headline") or "").strip() or headline
                cand_order = [str(s) for s in (parsed.get("tonight_order") or []) if str(s).strip()][:5]
                valid_basis = {"pyq_and_syllabus", "syllabus_inference", "weak_spot", "blind_spot"}
                cand_picks = [
                    GamePlanPick(
                        topic=str(x.get("topic") or "").strip()[:140],
                        why_it_matters=str(x.get("why_it_matters") or "").strip()[:300],
                        source_basis=x.get("source_basis") if x.get("source_basis") in valid_basis else "syllabus_inference",
                        action_tip=str(x.get("action_tip") or "").strip()[:240],
                    )
                    for x in (parsed.get("important_topics") or [])
                    if isinstance(x, dict) and str(x.get("topic") or "").strip()
                ][:6]
                cand_watch = [str(w) for w in (parsed.get("watch_outs") or []) if str(w).strip()][:4]
                all_txt = " ".join(
                    [cand_h]
                    + cand_order
                    + [f"{p.topic} {p.why_it_matters} {p.action_tip}" for p in cand_picks]
                    + cand_watch
                )
                claims_ok, unverified = verify_numeric_claims(all_txt, snapshot)
                headline = cand_h
                order = cand_order or order
                picks = cand_picks or picks
                watch_outs = cand_watch or watch_outs
                model_used = str(used_m)
            except Exception as exc:
                logger.warning("Game plan JSON parse failed, using local plan: %s", exc)

    now = utc_now()
    payload = {
        "headline": headline,
        "tonight_order": order,
        "important_topics": [p.model_dump() for p in picks],
        "watch_outs": watch_outs,
    }
    db.add(
        PyqInsightsCache(
            subject_id=subject_id,
            data_hash=data_hash,
            model_used=model_used,
            summary_json=json.dumps(payload, ensure_ascii=False),
            verified_claims_ok=claims_ok,
            unverified_numbers_json=json.dumps(unverified),
            created_at=now,
        )
    )
    db.commit()

    return GamePlanOut(
        subject_id=subject_id,
        model_used=model_used,
        cached=False,
        single_paper_mode=coach.summary.single_paper_mode,
        verified_claims_ok=claims_ok,
        unverified_numbers=unverified,
        headline=headline,
        tonight_order=order,
        important_topics=picks,
        watch_outs=watch_outs,
        generated_at=now,
    )
