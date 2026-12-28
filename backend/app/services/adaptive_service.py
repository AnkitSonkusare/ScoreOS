from __future__ import annotations

import json
import logging
import re
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.ai.providers.openai_compat import complete_chat_text
from app.core.exceptions import NotFoundError, ScoreOSError
from app.core.secrets import SecretStore
from app.database.session import get_session_factory
from app.models.academic import Subject, SyllabusTopic, SyllabusUnit
from app.models.adaptive import (
    AdaptationSuggestion,
    KnowledgeGap,
    LearningSignal,
    SubjectLearningProfile,
)
from app.models.chat import AIProviderConfig, Conversation
from app.models.system import LearnerProfile
from app.schemas.adaptive import (
    AdaptationSuggestionOut,
    AdaptiveOverviewOut,
    AdaptiveProfileOut,
    AdaptiveProfileUpdate,
    AdaptiveResetResult,
    KnowledgeGapCreate,
    KnowledgeGapOut,
    KnowledgeGapUpdate,
    ObservedPreferenceInsight,
    SignalActionResult,
    SignalCountItem,
    SubjectProfileOut,
    SubjectProfileUpsert,
)
from app.services.settings_service import get_learner_profile
from app.services.usage_stats_service import estimate_tokens, record_usage_event

logger = logging.getLogger(__name__)

# ---- Human-readable metadata for modes & signals ----

TEACHING_MODE_PROMPTS: dict[str, str] = {
    "concept": "Concept Mode: build intuition from basics before formalizing definitions and formulas.",
    "exam": "Exam-Ready Mode: structure answers for maximum marks (definitions, crisp points, key formulas, 2/5/10-mark framing).",
    "deep": "Deep Understanding Mode: explain underlying reasoning, derivations, edge cases, and why theorems hold.",
    "revision": "Quick Revision Mode: concise high-yield bullets, formula sheet, and pitfalls to avoid.",
    "numerical": "Numerical Mode: solve step by step—Given, Formula, Substitution, Units, Final Answer, sanity check.",
    "doubt": "Doubt Mode: pinpoint the exact confusion directly and clarify with a contrasting example.",
    "visual": "Visual Mode: use clean Markdown tables, structured step flows, ASCII/text diagrams, and concrete analogies.",
    "socratic": "Socratic Mode: guide the student with 1-2 short probing questions and hints before revealing the full answer.",
}

SIGNAL_META: dict[str, tuple[str, str]] = {
    "feedback_helpful": ("Marked Helpful", "positive"),
    "feedback_simpler": ("Asked for Simpler", "pace"),
    "feedback_too_fast": ("Too Fast", "pace"),
    "feedback_more_examples": ("More Examples", "style"),
    "feedback_exam_answer": ("Exam-Ready Format", "style"),
    "feedback_detailed": ("More Detail", "style"),
    "feedback_concise": ("Shorter / Concise", "style"),
    "feedback_visual": ("Visual / Tables", "style"),
    "chat_confusion": ("Confusion Detected", "confusion"),
    "chat_asks_examples": ("Requested Examples", "style"),
    "chat_asks_concise": ("Requested Summary", "style"),
    "chat_asks_steps": ("Requested Step-by-Step", "style"),
    "chat_asks_visual": ("Requested Diagram/Table", "style"),
    "chat_asks_exam": ("Exam Focus Cue", "style"),
    "chat_asks_deeper": ("Requested Derivation/Why", "style"),
    "chat_asks_simpler": ("Requested Simpler/Basics", "pace"),
    "regenerate": ("Regenerated Reply", "confusion"),
    "mode_switch": ("Switched Teaching Mode", "navigation"),
    "language_switch": ("Switched Language", "navigation"),
    "quiz_correct": ("Quick Check Correct", "quiz"),
    "quiz_partial": ("Quick Check Partial", "quiz"),
    "quiz_missed": ("Quick Check Missed", "quiz"),
    "syllabus_gap_hit": ("Syllabus Notes Missing", "confusion"),
}

# Multilingual (English + Hinglish) zero-cost continuous signal patterns
_IMPLICIT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "chat_confusion",
        re.compile(
            r"\b(samajh\s*nahi|nahi\s*samjh|didn'?t\s*understand|dont\s*understand|don'?t\s*understand|"
            r"still\s*confused|confused\s*about|not\s*clear|unclear|dobara\s*samjh|repeat\s*that|"
            r"explain\s*again|lost\s*me|makes\s*no\s*sense|kuch\s*nahi\s*aaya)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "chat_asks_simpler",
        re.compile(
            r"\b(simpler|in\s*simple|easy\s*words|easy\s*language|asan\s*bhasha|simple\s*me|"
            r"eli5|like\s*i'?m\s*5|too\s*fast|slow\s*down|basic\s*se|from\s*scratch)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "chat_asks_examples",
        re.compile(
            r"\b(example|examples|analogy|real[- ]life|udhar|udaharan|for\s*instance|sample\s*problem)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "chat_asks_concise",
        re.compile(
            r"\b(in\s*short|tl;?dr|concise|brief|short\s*me|quick\s*revision|summarize|summary|too\s*long|bullet\s*points)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "chat_asks_steps",
        re.compile(
            r"\b(step[- ]by[- ]step|step\s*wise|steps|har\s*step|line\s*by\s*line|walk\s*me\s*through)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "chat_asks_visual",
        re.compile(
            r"\b(diagram|table|compare|comparison|flowchart|visualize|visual|chart|difference\s*between)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "chat_asks_exam",
        re.compile(
            r"\b(exam[- ]ready|exam\s*answer|for\s*exam|\b\d+\s*marks?\b|marking\s*scheme|important\s*for\s*exam|pyq|viva)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "chat_asks_deeper",
        re.compile(
            r"\b(derive|derivation|proof|prove\s*that|why\s*does|deep\s*dive|intuition\s*behind|first\s*principles)\b",
            re.IGNORECASE,
        ),
    ),
]

_SUGGESTION_THRESHOLD = 3


def serialize_profile(p: LearnerProfile) -> AdaptiveProfileOut:
    return AdaptiveProfileOut(
        display_name=p.display_name,
        preferred_language=p.preferred_language,
        secondary_language=p.secondary_language,
        english_proficiency=getattr(p, "english_proficiency", "comfortable") or "comfortable",
        existing_knowledge_level=getattr(p, "existing_knowledge_level", "mixed") or "mixed",
        explanation_complexity=p.explanation_complexity,
        learning_pace=p.learning_pace,
        teaching_style=p.teaching_style,
        exam_orientation=p.exam_orientation,
        default_teaching_mode=getattr(p, "default_teaching_mode", "auto") or "auto",
        academic_goals=getattr(p, "academic_goals", None),
        subject_interests=getattr(p, "subject_interests", None),
        global_target_marks=getattr(p, "global_target_marks", None),
        adaptive_enabled=bool(getattr(p, "adaptive_enabled", True)),
        auto_exam_urgency=bool(getattr(p, "auto_exam_urgency", True)),
        llm_gap_extractor_enabled=bool(getattr(p, "llm_gap_extractor_enabled", False)),
        updated_at=p.updated_at,
    )


def update_adaptive_profile(db: Session, patch: AdaptiveProfileUpdate) -> AdaptiveProfileOut:
    profile = get_learner_profile(db)
    for k, v in patch.model_dump(exclude_unset=True).items():
        setattr(profile, k, v)
    db.commit()
    db.refresh(profile)
    return serialize_profile(profile)


def serialize_subject_profile(db: Session, sp: SubjectLearningProfile) -> SubjectProfileOut:
    sname = db.query(Subject.name).filter(Subject.id == sp.subject_id).scalar()
    return SubjectProfileOut(
        id=sp.id,
        subject_id=sp.subject_id,
        subject_name=sname,
        preferred_language=sp.preferred_language,
        explanation_complexity=sp.explanation_complexity,
        learning_pace=sp.learning_pace,
        teaching_style=sp.teaching_style,
        exam_orientation=sp.exam_orientation,
        default_teaching_mode=sp.default_teaching_mode,
        notes=sp.notes,
        updated_at=sp.updated_at,
    )


def upsert_subject_profile(
    db: Session, subject_id: str, payload: SubjectProfileUpsert
) -> SubjectProfileOut:
    subj = db.query(Subject).filter(Subject.id == subject_id).first()
    if not subj:
        raise NotFoundError("Subject", subject_id)
    row = (
        db.query(SubjectLearningProfile)
        .filter(SubjectLearningProfile.subject_id == subject_id)
        .first()
    )
    data = payload.model_dump(exclude_unset=True)
    if row is None:
        row = SubjectLearningProfile(subject_id=subject_id, **data)
        db.add(row)
    else:
        for k, v in data.items():
            setattr(row, k, v)
    db.commit()
    db.refresh(row)
    return serialize_subject_profile(db, row)


def delete_subject_profile(db: Session, subject_id: str) -> None:
    row = (
        db.query(SubjectLearningProfile)
        .filter(SubjectLearningProfile.subject_id == subject_id)
        .first()
    )
    if row:
        db.delete(row)
        db.commit()


# ---- Knowledge Gaps ----

def _serialize_gap(db: Session, g: KnowledgeGap) -> KnowledgeGapOut:
    sname = db.query(Subject.name).filter(Subject.id == g.subject_id).scalar() if g.subject_id else None
    ttitle = db.query(SyllabusTopic.title).filter(SyllabusTopic.id == g.topic_id).scalar() if g.topic_id else None
    return KnowledgeGapOut(
        id=g.id,
        subject_id=g.subject_id,
        subject_name=sname,
        unit_id=g.unit_id,
        topic_id=g.topic_id,
        topic_title=ttitle,
        gap_type=g.gap_type,
        concept=g.concept,
        description=g.description,
        source=g.source,
        severity=g.severity,
        status=g.status,
        hit_count=g.hit_count,
        last_seen_at=g.last_seen_at,
        resolved_at=g.resolved_at,
        created_at=g.created_at,
        updated_at=g.updated_at,
    )


def upsert_knowledge_gap(
    db: Session,
    *,
    concept: str,
    subject_id: str | None = None,
    unit_id: str | None = None,
    topic_id: str | None = None,
    gap_type: str = "understanding",
    description: str | None = None,
    source: str = "chat_confusion",
    severity: str | None = None,
    commit: bool = True,
) -> KnowledgeGap:
    cleaned = " ".join((concept or "").strip().split())[:240]
    if not cleaned:
        raise ScoreOSError("Concept cannot be empty.", code="invalid_concept")

    now = datetime.now(timezone.utc)
    existing_q = db.query(KnowledgeGap).filter(KnowledgeGap.gap_type == gap_type)
    if subject_id:
        existing_q = existing_q.filter(KnowledgeGap.subject_id == subject_id)
    else:
        existing_q = existing_q.filter(KnowledgeGap.subject_id.is_(None))
    target_low = cleaned.lower()
    existing = next(
        (g for g in existing_q.all() if g.concept.strip().lower() == target_low),
        None,
    )
    if existing:
        if existing.status == "dismissed" and source != "manual":
            return existing
        existing.hit_count = int(existing.hit_count or 1) + 1
        existing.last_seen_at = now
        if existing.status == "resolved":
            existing.status = "open"
            existing.resolved_at = None
        if existing.hit_count >= 4:
            existing.severity = "high"
        elif existing.hit_count >= 2 and existing.severity == "low":
            existing.severity = "medium"
        if severity and source == "manual":
            existing.severity = severity
        if description and (not existing.description or len(description) > len(existing.description)):
            existing.description = description[:800]
        if topic_id and not existing.topic_id:
            existing.topic_id = topic_id
        if unit_id and not existing.unit_id:
            existing.unit_id = unit_id
        if commit:
            db.commit()
            db.refresh(existing)
        return existing

    gap = KnowledgeGap(
        subject_id=subject_id,
        unit_id=unit_id,
        topic_id=topic_id,
        gap_type=gap_type,
        concept=cleaned,
        description=description[:800] if description else None,
        source=source,
        severity=severity or "medium",
        status="open",
        hit_count=1,
        last_seen_at=now,
    )
    db.add(gap)
    if commit:
        db.commit()
        db.refresh(gap)
    return gap


def list_knowledge_gaps(
    db: Session,
    *,
    subject_id: str | None = None,
    status: str | None = None,
    gap_type: str | None = None,
) -> list[KnowledgeGapOut]:
    q = db.query(KnowledgeGap)
    if subject_id:
        q = q.filter(KnowledgeGap.subject_id == subject_id)
    if status and status != "all":
        q = q.filter(KnowledgeGap.status == status)
    if gap_type and gap_type != "all":
        q = q.filter(KnowledgeGap.gap_type == gap_type)
    rows = q.order_by(desc(KnowledgeGap.last_seen_at)).all()
    return [_serialize_gap(db, g) for g in rows]


def create_manual_gap(db: Session, payload: KnowledgeGapCreate) -> KnowledgeGapOut:
    g = upsert_knowledge_gap(
        db,
        concept=payload.concept,
        subject_id=payload.subject_id,
        unit_id=payload.unit_id,
        topic_id=payload.topic_id,
        gap_type=payload.gap_type,
        description=payload.description,
        source="manual",
        severity=payload.severity,
        commit=True,
    )
    return _serialize_gap(db, g)


def update_knowledge_gap(
    db: Session, gap_id: str, payload: KnowledgeGapUpdate
) -> KnowledgeGapOut:
    g = db.query(KnowledgeGap).filter(KnowledgeGap.id == gap_id).first()
    if not g:
        raise NotFoundError("Knowledge gap", gap_id)
    data = payload.model_dump(exclude_unset=True)
    for k, v in data.items():
        setattr(g, k, v)
    if data.get("status") == "resolved":
        g.resolved_at = datetime.now(timezone.utc)
    elif data.get("status") in ("open", "improving"):
        g.resolved_at = None
    db.commit()
    db.refresh(g)
    return _serialize_gap(db, g)


def delete_knowledge_gap(db: Session, gap_id: str) -> None:
    g = db.query(KnowledgeGap).filter(KnowledgeGap.id == gap_id).first()
    if not g:
        raise NotFoundError("Knowledge gap", gap_id)
    db.delete(g)
    db.commit()


# ---- Continuous Signal Tracker & Suggest-then-Apply ----

def detect_implicit_chat_signals(user_text: str) -> list[str]:
    text = (user_text or "").strip()
    if not text:
        return []
    hits: list[str] = []
    for sig_type, pattern in _IMPLICIT_PATTERNS:
        if pattern.search(text):
            hits.append(sig_type)
    return hits


def _current_effective_field(
    profile: LearnerProfile, sp: SubjectLearningProfile | None, field: str
) -> str:
    if sp is not None:
        val = getattr(sp, field, None)
        if val:
            return str(val)
    return str(getattr(profile, field, "") or "")


def _suggestion_exists(
    db: Session,
    *,
    subject_id: str | None,
    target_field: str,
    suggested_value: str,
) -> bool:
    cutoff = datetime.now(timezone.utc) - timedelta(days=14)
    q = db.query(AdaptationSuggestion).filter(
        AdaptationSuggestion.target_field == target_field,
        AdaptationSuggestion.suggested_value == suggested_value,
    )
    if subject_id:
        q = q.filter(AdaptationSuggestion.subject_id == subject_id)
    else:
        q = q.filter(AdaptationSuggestion.subject_id.is_(None))
    for s in q.all():
        if s.status == "pending":
            return True
        if s.status in ("dismissed", "applied") and s.updated_at >= cutoff:
            return True
    return False


def evaluate_adaptation_suggestions(
    db: Session, *, subject_id: str | None = None
) -> int:
    """Inspects last 30 days of learning signals and creates transparent Suggest-then-Apply cards."""
    profile = get_learner_profile(db)
    if not getattr(profile, "adaptive_enabled", True):
        return 0

    sp = (
        db.query(SubjectLearningProfile)
        .filter(SubjectLearningProfile.subject_id == subject_id)
        .first()
        if subject_id
        else None
    )
    since = datetime.now(timezone.utc) - timedelta(days=30)
    q = db.query(LearningSignal).filter(LearningSignal.created_at >= since)
    if subject_id:
        q = q.filter(LearningSignal.subject_id == subject_id)
    signals = q.all()
    if len(signals) < _SUGGESTION_THRESHOLD:
        return 0

    counts = Counter(s.signal_type for s in signals)
    mode_picks = Counter()
    lang_picks = Counter()
    for s in signals:
        if s.signal_type == "mode_switch":
            try:
                m = json.loads(s.value_json).get("mode")
                if m and m != "auto":
                    mode_picks[str(m)] += 1
            except Exception:
                pass
        elif s.signal_type == "language_switch":
            try:
                lang = json.loads(s.value_json).get("language")
                if lang:
                    lang_picks[str(lang)] += 1
            except Exception:
                pass

    scope_label = "this subject" if subject_id else "your study chats"
    candidates: list[tuple[str, str, str, int]] = []

    ex_hits = counts["feedback_more_examples"] + counts["chat_asks_examples"]
    if ex_hits >= _SUGGESTION_THRESHOLD:
        candidates.append((
            "teaching_style",
            "examples_first",
            f"You asked for examples {ex_hits} times in {scope_label}. Lead with concrete examples before formal definitions?",
            ex_hits,
        ))

    pace_slow_hits = counts["feedback_too_fast"] + counts["quiz_missed"]
    if pace_slow_hits >= _SUGGESTION_THRESHOLD:
        candidates.append((
            "learning_pace",
            "slow",
            f"Detected {pace_slow_hits} pace/check signals suggesting explanations felt rushed in {scope_label}. Switch to a slower, prerequisite-first pace?",
            pace_slow_hits,
        ))

    simpler_hits = counts["feedback_simpler"] + counts["chat_asks_simpler"]
    if simpler_hits >= _SUGGESTION_THRESHOLD:
        candidates.append((
            "explanation_complexity",
            "beginner",
            f"You requested simpler explanations {simpler_hits} times in {scope_label}. Start from first principles by default?",
            simpler_hits,
        ))

    concise_hits = counts["feedback_concise"] + counts["chat_asks_concise"]
    if concise_hits >= _SUGGESTION_THRESHOLD:
        candidates.append((
            "teaching_style",
            "concise",
            f"You preferred shorter summaries {concise_hits} times in {scope_label}. Switch style to crisp bullet summaries?",
            concise_hits,
        ))

    steps_hits = counts["chat_asks_steps"]
    if steps_hits >= _SUGGESTION_THRESHOLD:
        candidates.append((
            "teaching_style",
            "step_by_step",
            f"You asked for step-by-step breakdowns {steps_hits} times in {scope_label}. Make Step-by-Step your default?",
            steps_hits,
        ))

    detail_hits = counts["feedback_detailed"] + counts["chat_asks_deeper"]
    if detail_hits >= _SUGGESTION_THRESHOLD:
        candidates.append((
            "teaching_style",
            "detailed",
            f"You asked for deeper derivations {detail_hits} times in {scope_label}. Prefer detailed derivations by default?",
            detail_hits,
        ))

    exam_hits = counts["feedback_exam_answer"] + counts["chat_asks_exam"]
    if exam_hits >= _SUGGESTION_THRESHOLD:
        candidates.append((
            "exam_orientation",
            "marks_focused",
            f"You asked for exam-ready answers {exam_hits} times in {scope_label}. Switch orientation to marks-focused?",
            exam_hits,
        ))

    visual_hits = counts["feedback_visual"] + counts["chat_asks_visual"]
    if visual_hits >= _SUGGESTION_THRESHOLD:
        candidates.append((
            "default_teaching_mode",
            "visual",
            f"You requested tables/comparisons {visual_hits} times in {scope_label}. Set Visual Mode as the default?",
            visual_hits,
        ))

    if counts["quiz_correct"] >= 4 and counts["feedback_too_fast"] == 0 and counts["quiz_missed"] == 0:
        candidates.append((
            "learning_pace",
            "fast",
            f"You aced {counts['quiz_correct']} quick checks with zero pace complaints in {scope_label}. Move at a faster pace?",
            counts["quiz_correct"],
        ))

    if mode_picks:
        top_mode, top_cnt = mode_picks.most_common(1)[0]
        if top_cnt >= _SUGGESTION_THRESHOLD:
            candidates.append((
                "default_teaching_mode",
                top_mode,
                f"You manually switched to {top_mode.title()} Mode {top_cnt} times in {scope_label}. Make it the default?",
                top_cnt,
            ))

    if lang_picks:
        top_lang, lang_cnt = lang_picks.most_common(1)[0]
        if lang_cnt >= _SUGGESTION_THRESHOLD:
            candidates.append((
                "preferred_language",
                top_lang,
                f"You switched chat language to {top_lang} {lang_cnt} times in {scope_label}. Use {top_lang} as default?",
                lang_cnt,
            ))

    created = 0
    for field, value, reason, ev_count in candidates:
        current = _current_effective_field(profile, sp, field)
        if current.lower() == value.lower():
            continue
        if _suggestion_exists(db, subject_id=subject_id, target_field=field, suggested_value=value):
            continue
        db.add(
            AdaptationSuggestion(
                subject_id=subject_id,
                target_field=field,
                suggested_value=value,
                reason=reason,
                evidence_count=ev_count,
                status="pending",
            )
        )
        created += 1

    if created:
        db.commit()
    return created


def record_learning_signal(
    db: Session,
    *,
    signal_type: str,
    subject_id: str | None = None,
    topic_id: str | None = None,
    conversation_id: str | None = None,
    message_id: str | None = None,
    concept: str | None = None,
    value: dict[str, Any] | None = None,
    commit: bool = True,
) -> SignalActionResult:
    profile = get_learner_profile(db)
    if not getattr(profile, "adaptive_enabled", True):
        return SignalActionResult(
            recorded=False,
            signal_type=signal_type,
            message="Adaptive signal tracking is paused in Settings.",
        )

    if conversation_id and (not subject_id or not topic_id):
        conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
        if conv:
            subject_id = subject_id or conv.subject_id
            topic_id = topic_id or conv.topic_id

    db.add(
        LearningSignal(
            subject_id=subject_id,
            topic_id=topic_id,
            conversation_id=conversation_id,
            message_id=message_id,
            signal_type=signal_type,
            value_json=json.dumps(value or {}),
        )
    )
    if commit:
        db.commit()

    gap_updated = False
    if signal_type in ("feedback_simpler", "feedback_too_fast", "chat_confusion", "quiz_missed"):
        gap_concept = concept
        if not gap_concept and topic_id:
            gap_concept = db.query(SyllabusTopic.title).filter(SyllabusTopic.id == topic_id).scalar()
        if gap_concept:
            upsert_knowledge_gap(
                db,
                concept=gap_concept,
                subject_id=subject_id,
                topic_id=topic_id,
                gap_type="understanding",
                source="feedback" if signal_type.startswith("feedback_") else signal_type,
                description=f"Triggered via {SIGNAL_META.get(signal_type, (signal_type, ''))[0]}.",
                commit=True,
            )
            gap_updated = True

    new_sugs = 0
    if commit:
        new_sugs = evaluate_adaptation_suggestions(db, subject_id=subject_id)
        if subject_id:
            new_sugs += evaluate_adaptation_suggestions(db, subject_id=None)

    friendly = SIGNAL_META.get(signal_type, (signal_type.replace("_", " ").title(), "style"))[0]
    msg = f"Noted: {friendly}"
    if new_sugs > 0:
        msg += " · New suggestion ready in Settings → Adaptive Learning"
    return SignalActionResult(
        recorded=True,
        signal_type=signal_type,
        new_suggestions=new_sugs,
        gap_updated=gap_updated,
        message=msg,
    )


def _serialize_suggestion(db: Session, s: AdaptationSuggestion) -> AdaptationSuggestionOut:
    profile = get_learner_profile(db)
    sp = (
        db.query(SubjectLearningProfile)
        .filter(SubjectLearningProfile.subject_id == s.subject_id)
        .first()
        if s.subject_id
        else None
    )
    sname = db.query(Subject.name).filter(Subject.id == s.subject_id).scalar() if s.subject_id else None
    return AdaptationSuggestionOut(
        id=s.id,
        subject_id=s.subject_id,
        subject_name=sname,
        target_field=s.target_field,
        suggested_value=s.suggested_value,
        current_value=_current_effective_field(profile, sp, s.target_field),
        reason=s.reason,
        evidence_count=s.evidence_count,
        status=s.status,
        created_at=s.created_at,
    )


def apply_suggestion(db: Session, suggestion_id: str) -> AdaptationSuggestionOut:
    s = db.query(AdaptationSuggestion).filter(AdaptationSuggestion.id == suggestion_id).first()
    if not s:
        raise NotFoundError("Adaptation suggestion", suggestion_id)
    allowed_fields = {
        "preferred_language",
        "explanation_complexity",
        "learning_pace",
        "teaching_style",
        "exam_orientation",
        "default_teaching_mode",
    }
    if s.target_field not in allowed_fields:
        raise ScoreOSError(f"Unsupported field '{s.target_field}'", code="invalid_suggestion")

    if s.subject_id:
        sp = (
            db.query(SubjectLearningProfile)
            .filter(SubjectLearningProfile.subject_id == s.subject_id)
            .first()
        )
        if sp is None:
            sp = SubjectLearningProfile(subject_id=s.subject_id)
            db.add(sp)
        setattr(sp, s.target_field, s.suggested_value)
    else:
        profile = get_learner_profile(db)
        setattr(profile, s.target_field, s.suggested_value)

    s.status = "applied"
    db.commit()
    db.refresh(s)
    return _serialize_suggestion(db, s)


def dismiss_suggestion(db: Session, suggestion_id: str) -> AdaptationSuggestionOut:
    s = db.query(AdaptationSuggestion).filter(AdaptationSuggestion.id == suggestion_id).first()
    if not s:
        raise NotFoundError("Adaptation suggestion", suggestion_id)
    s.status = "dismissed"
    db.commit()
    db.refresh(s)
    return _serialize_suggestion(db, s)


# ---- Effective Profile & Compact Adaptive Prompt Block (~120-200 tokens) ----

def _compute_exam_hint(subject: Subject | None, auto_urgency: bool) -> str | None:
    if subject is None:
        return None
    parts: list[str] = []
    if subject.max_marks:
        parts.append(f"Max {int(subject.max_marks)} marks")
    if subject.target_marks:
        parts.append(f"Target {int(subject.target_marks)}")
    if subject.exam_date:
        try:
            exam_dt = date.fromisoformat(subject.exam_date[:10])
            days_left = (exam_dt - date.today()).days
            if days_left >= 0:
                if auto_urgency and days_left <= 10:
                    parts.append(
                        f"Exam in {days_left}d (HIGH URGENCY: prioritize exam-ready definitions, high-yield derivations, mark-weight structure, and weak topics)"
                    )
                else:
                    parts.append(f"Exam in {days_left}d")
        except ValueError:
            pass
    return " · ".join(parts) if parts else None


def build_adaptive_context_block(
    db: Session,
    *,
    subject_id: str | None = None,
    topic_id: str | None = None,
    conversation: Conversation | None = None,
) -> tuple[str, dict[str, Any]]:
    """Builds a tight ~120-200 token adaptive profile block injected into AI Chat."""
    profile = get_learner_profile(db)
    sp = (
        db.query(SubjectLearningProfile)
        .filter(SubjectLearningProfile.subject_id == subject_id)
        .first()
        if subject_id
        else None
    )
    subject = db.query(Subject).filter(Subject.id == subject_id).first() if subject_id else None

    eff_lang = (
        (conversation.session_language if conversation and conversation.session_language else None)
        or (sp.preferred_language if sp and sp.preferred_language else None)
        or profile.preferred_language
    )
    eff_complexity = (sp.explanation_complexity if sp and sp.explanation_complexity else None) or profile.explanation_complexity
    eff_pace = (sp.learning_pace if sp and sp.learning_pace else None) or profile.learning_pace
    eff_style = (sp.teaching_style if sp and sp.teaching_style else None) or profile.teaching_style
    eff_exam = (sp.exam_orientation if sp and sp.exam_orientation else None) or profile.exam_orientation
    eff_mode = (
        (conversation.teaching_mode if conversation and conversation.teaching_mode and conversation.teaching_mode != "auto" else None)
        or (sp.default_teaching_mode if sp and sp.default_teaching_mode and sp.default_teaching_mode != "auto" else None)
        or (getattr(profile, "default_teaching_mode", "auto") or "auto")
    )

    exam_hint = _compute_exam_hint(subject, bool(getattr(profile, "auto_exam_urgency", True)))

    lines = [
        f"lang={eff_lang}" + (f"/{profile.secondary_language}" if profile.secondary_language else "")
        + f" eng={getattr(profile, 'english_proficiency', 'comfortable')} (keep full rigor)",
        f"lvl={getattr(profile, 'existing_knowledge_level', 'mixed')} depth={eff_complexity} pace={eff_pace} style={eff_style} exam={eff_exam}",
    ]
    if eff_mode and eff_mode != "auto" and eff_mode in TEACHING_MODE_PROMPTS:
        lines.append(f"mode={TEACHING_MODE_PROMPTS[eff_mode]}")
    if exam_hint:
        lines.append(f"exam_ctx={exam_hint}")
    if getattr(profile, "global_target_marks", None) and not (subject and subject.target_marks):
        lines.append(f"target={int(profile.global_target_marks)}%")
    if getattr(profile, "academic_goals", None):
        lines.append(f"goals={str(profile.academic_goals).strip()[:120]}")
    if sp and sp.notes:
        lines.append(f"subj_note={sp.notes.strip()[:120]}")

    # Inject top 3 open understanding gaps relevant to this subject (compact!)
    gap_q = db.query(KnowledgeGap).filter(
        KnowledgeGap.status.in_(["open", "improving"]),
        KnowledgeGap.gap_type == "understanding",
    )
    if subject_id:
        gap_q = gap_q.filter(KnowledgeGap.subject_id == subject_id)
    open_gaps = gap_q.order_by(desc(KnowledgeGap.hit_count), desc(KnowledgeGap.last_seen_at)).limit(3).all()
    if open_gaps:
        g_list = "; ".join(f"{g.concept}({g.severity},x{g.hit_count})" for g in open_gaps)
        lines.append(f"weak={g_list} (reinforce briefly if relevant)")

    # Compact ~15-token PYQ hot-topics hook ONLY when pyq_intelligence module is active
    if subject_id:
        try:
            from app.services.pyq_analytics_service import get_hot_pyq_summary_for_prompt
            from app.services.pyq_service import is_pyq_module_enabled

            if is_pyq_module_enabled(db):
                hot_pyq = get_hot_pyq_summary_for_prompt(db, subject_id)
                if hot_pyq:
                    lines.append(f"pyq_hot={hot_pyq}")
        except Exception:
            pass

    block = "\n".join(lines)

    meta = {
        "effective_language": eff_lang,
        "effective_complexity": eff_complexity,
        "effective_pace": eff_pace,
        "effective_style": eff_style,
        "effective_exam_orientation": eff_exam,
        "effective_mode": eff_mode,
        "exam_hint": exam_hint,
        "open_gaps_injected": [g.concept for g in open_gaps],
    }
    return block, meta


def _compute_observed_insights(signals: list[LearningSignal]) -> list[ObservedPreferenceInsight]:
    if not signals:
        return []
    c = Counter(s.signal_type for s in signals)
    insights: list[ObservedPreferenceInsight] = []

    style_buckets = {
        "Examples-first": c["feedback_more_examples"] + c["chat_asks_examples"],
        "Step-by-step": c["chat_asks_steps"],
        "Concise summaries": c["feedback_concise"] + c["chat_asks_concise"],
        "Exam-ready structure": c["feedback_exam_answer"] + c["chat_asks_exam"],
        "Visual & tables": c["feedback_visual"] + c["chat_asks_visual"],
        "Deep derivations": c["feedback_detailed"] + c["chat_asks_deeper"],
    }
    total_style = sum(style_buckets.values())
    if total_style > 0:
        label, count = max(style_buckets.items(), key=lambda kv: kv[1])
        insights.append(
            ObservedPreferenceInsight(
                dimension="Preferred Explanation Style",
                top_signal=label,
                score_pct=round(count / total_style * 100),
                evidence_count=count,
            )
        )

    pace_slow = c["feedback_too_fast"] + c["feedback_simpler"] + c["chat_asks_simpler"] + c["quiz_missed"]
    pace_fast = c["feedback_helpful"] + c["quiz_correct"]
    total_pace = pace_slow + pace_fast
    if total_pace > 0:
        if pace_slow > pace_fast:
            insights.append(
                ObservedPreferenceInsight(
                    dimension="Pacing Signal",
                    top_signal="Needs slower / clearer steps",
                    score_pct=round(pace_slow / total_pace * 100),
                    evidence_count=pace_slow,
                )
            )
        else:
            insights.append(
                ObservedPreferenceInsight(
                    dimension="Pacing Signal",
                    top_signal="Comfortable with current pace",
                    score_pct=round(pace_fast / total_pace * 100),
                    evidence_count=pace_fast,
                )
            )

    quiz_tot = c["quiz_correct"] + c["quiz_partial"] + c["quiz_missed"]
    if quiz_tot > 0:
        weighted = (c["quiz_correct"] * 1.0 + c["quiz_partial"] * 0.5) / quiz_tot
        insights.append(
            ObservedPreferenceInsight(
                dimension="Quick Check Accuracy",
                top_signal=f"{c['quiz_correct']}/{quiz_tot} fully correct",
                score_pct=round(weighted * 100),
                evidence_count=quiz_tot,
            )
        )
    return insights


def get_adaptive_overview(
    db: Session, *, subject_id: str | None = None
) -> AdaptiveOverviewOut:
    profile = get_learner_profile(db)
    subj_profiles = [
        serialize_subject_profile(db, sp)
        for sp in db.query(SubjectLearningProfile).all()
    ]
    pending = [
        _serialize_suggestion(db, s)
        for s in db.query(AdaptationSuggestion)
        .filter(AdaptationSuggestion.status == "pending")
        .order_by(desc(AdaptationSuggestion.created_at))
        .all()
    ]
    all_gaps = db.query(KnowledgeGap).all()
    open_cnt = sum(1 for g in all_gaps if g.status in ("open", "improving") and g.gap_type == "understanding")
    notes_cnt = sum(1 for g in all_gaps if g.status in ("open", "improving") and g.gap_type == "notes_missing")
    resolved_cnt = sum(1 for g in all_gaps if g.status == "resolved")

    since = datetime.now(timezone.utc) - timedelta(days=30)
    signals = db.query(LearningSignal).filter(LearningSignal.created_at >= since).all()
    counts = Counter(s.signal_type for s in signals)
    signal_counts = [
        SignalCountItem(
            signal_type=sig_type,
            label=SIGNAL_META.get(sig_type, (sig_type, "style"))[0],
            count=cnt,
            category=SIGNAL_META.get(sig_type, (sig_type, "style"))[1],  # type: ignore[arg-type]
        )
        for sig_type, cnt in counts.most_common(12)
    ]

    block, meta = build_adaptive_context_block(db, subject_id=subject_id)
    preview_sname = (
        db.query(Subject.name).filter(Subject.id == subject_id).scalar()
        if subject_id
        else None
    )

    return AdaptiveOverviewOut(
        profile=serialize_profile(profile),
        subject_profiles=subj_profiles,
        pending_suggestions=pending,
        open_gaps_count=open_cnt,
        notes_gaps_count=notes_cnt,
        resolved_gaps_count=resolved_cnt,
        total_signals_30d=len(signals),
        signal_counts=signal_counts,
        observed_insights=_compute_observed_insights(signals),
        prompt_preview=block,
        prompt_token_estimate=estimate_tokens(block),
        active_exam_hint=meta.get("exam_hint"),
        preview_subject_id=subject_id,
        preview_subject_name=preview_sname,
    )


def reset_learned_data(db: Session, *, include_manual_gaps: bool = False) -> AdaptiveResetResult:
    sig_del = db.query(LearningSignal).delete()
    sug_del = db.query(AdaptationSuggestion).delete()
    gap_q = db.query(KnowledgeGap)
    if not include_manual_gaps:
        gap_q = gap_q.filter(KnowledgeGap.source != "manual")
    gap_del = gap_q.delete(synchronize_session=False)
    db.commit()
    return AdaptiveResetResult(
        signals_deleted=int(sig_del),
        suggestions_deleted=int(sug_del),
        gaps_deleted=int(gap_del),
    )


# ---- Optional Lightweight Background LLM Gap Extractor ----

async def run_background_gap_extraction(
    *,
    user_text: str,
    assistant_text: str,
    subject_id: str | None,
    topic_id: str | None,
    conversation_id: str,
    provider_id: str,
    model: str,
    secret_store: SecretStore,
) -> None:
    """Runs safely AFTER the SSE done event with its own DB session — zero chat latency."""
    if not user_text.strip() or len(user_text.strip()) < 10:
        return
    factory = get_session_factory()
    with factory() as db:
        profile = get_learner_profile(db)
        if not getattr(profile, "llm_gap_extractor_enabled", False):
            return
        prov = db.query(AIProviderConfig).filter(AIProviderConfig.id == provider_id).first()
        if not prov:
            return
        api_key = secret_store.decrypt(prov.encrypted_api_key)
        prompt = (
            "Extract up to 2 concrete academic concept gaps or confusions the student revealed in this exchange. "
            "If the student shows NO confusion or gap, return []. "
            'Return strict JSON array only: [{"concept": "short concept name", "reason": "1-sentence gap"}].\n\n'
            f"Student message:\n{user_text[:600]}\n\n"
            f"Assistant reply excerpt:\n{assistant_text[:500]}"
        )
        usage_out: dict[str, Any] = {}
        t0 = time.monotonic()
        try:
            raw = await complete_chat_text(
                base_url=prov.base_url,
                api_key=api_key,
                provider_type=prov.provider_type,
                model=model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.0,
                max_tokens=180,
                timeout_seconds=18,
                usage_out=usage_out,
            )
            dur_ms = int((time.monotonic() - t0) * 1000)
            inp_tok = int(usage_out.get("prompt_tokens") or estimate_tokens(prompt))
            out_tok = int(usage_out.get("completion_tokens") or estimate_tokens(raw))
            record_usage_event(
                db,
                purpose="gap_extractor",
                provider_name=prov.name,
                model=model,
                is_local=bool(prov.is_local),
                subject_id=subject_id,
                conversation_id=conversation_id,
                input_tokens=inp_tok,
                output_tokens=out_tok,
                total_tokens=int(usage_out.get("total_tokens") or (inp_tok + out_tok)),
                tokens_estimated=not bool(usage_out.get("prompt_tokens")),
                duration_ms=dur_ms,
                commit=True,
            )
            match = re.search(r"\[.*\]", raw, flags=re.DOTALL)
            if not match:
                return
            items = json.loads(match.group(0))
            if isinstance(items, list):
                for item in items[:2]:
                    if isinstance(item, dict) and item.get("concept"):
                        upsert_knowledge_gap(
                            db,
                            concept=str(item["concept"]),
                            subject_id=subject_id,
                            topic_id=topic_id,
                            gap_type="understanding",
                            description=str(item.get("reason") or "")[:300] or None,
                            source="llm_extractor",
                            severity="medium",
                            commit=True,
                        )
        except Exception as exc:
            logger.debug("Background LLM gap extraction skipped: %s", exc)
