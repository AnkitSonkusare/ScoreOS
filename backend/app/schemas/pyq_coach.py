"""Pydantic schemas for the student-first PYQ Exam Coach."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

NotesQuality = Literal["rich", "available", "thin", "missing"]


class CoachDataWarning(BaseModel):
    code: str
    severity: Literal["high", "medium", "low"] = "medium"
    message: str
    action_label: str
    paper_id: str | None = None
    question_id: str | None = None
    fix_kind: Literal["edit_paper", "fix_question"]


class CoachTopicRecommendation(BaseModel):
    topic_id: str
    topic_title: str
    unit_id: str | None = None
    unit_label: str | None = None
    bucket: Literal["must_master", "blind_spot", "already_safe"]
    priority_score: int
    papers_seen: int = 0
    papers_analyzed: int = 0
    marks_total: float = 0.0
    marks_share_pct: float = 0.0
    attempt_count: int = 0
    mastery_pct: float | None = None
    dominant_mistake: str | None = None
    notes_quality: NotesQuality = "missing"
    notes_files_count: int = 0
    notes_chunks_count: int = 0
    is_untested_syllabus: bool = False
    has_open_gap: bool = False
    reasons: list[str] = Field(default_factory=list)
    recommended_action: str


class CoachStartHere(BaseModel):
    must_master: list[CoachTopicRecommendation] = Field(default_factory=list)
    blind_spots: list[CoachTopicRecommendation] = Field(default_factory=list)
    already_safe: list[CoachTopicRecommendation] = Field(default_factory=list)
    safe_gate_note: str = "Topics move to Already Safe only after 2+ practice attempts with ≥75% accuracy and no open weak spot."


class CoachUnitMarksItem(BaseModel):
    unit_id: str
    unit_label: str
    marks_total: float
    marks_share_pct: float
    question_count: int
    papers_with_unit: int
    notes_quality: NotesQuality
    notes_files_count: int
    notes_chunks_count: int


class CoachMarksDistribution(BaseModel):
    headline: str
    papers_analyzed: int
    total_assessed_marks: float
    has_optional_choice: bool = False
    choice_note: str | None = None
    mapping_completeness_pct: float = 100.0
    unmapped_questions_count: int = 0
    units: list[CoachUnitMarksItem] = Field(default_factory=list)


class CoachWarningSource(BaseModel):
    question_id: str
    paper_id: str
    paper_label: str
    question_number: str
    sub_label: str | None = None
    marks: float | None = None
    cognitive_level: str
    question_type: str
    question_text: str


class CoachExaminerWarning(BaseModel):
    id: str
    kind: Literal["depth_escalation", "numerical_variation", "format_shift", "concept_combination"]
    title: str
    explanation: str
    advice: str
    topic_id: str | None = None
    topic_title: str | None = None
    unit_id: str | None = None
    sources: list[CoachWarningSource] = Field(default_factory=list)


class CoachTimeBudget(BaseModel):
    has_paper_timing: bool = False
    recommended_minutes_per_mark: float | None = None
    raw_minutes_per_mark: float | None = None
    paper_reference: str | None = None
    caveat: str | None = None
    timed_attempts_count: int = 0
    min_attempts_required: int = 3
    pacing_unlocked: bool = False
    actual_avg_minutes_per_mark: float | None = None
    delta_minutes_per_mark: float | None = None
    pacing_feedback: str | None = None


class CoachMistakeFix(BaseModel):
    category: str
    label: str
    count: int
    advice: str
    affected_topics: list[str] = Field(default_factory=list)


class CoachPersonalCoaching(BaseModel):
    total_attempts: int = 0
    min_attempts_required: int = 3
    coaching_unlocked: bool = False
    unlock_message: str
    avg_score_pct: float | None = None
    time_budget: CoachTimeBudget
    mark_leaks: list[CoachMistakeFix] = Field(default_factory=list)


class CoachPaperSummary(BaseModel):
    papers_count: int
    questions_count: int
    repeats_count: int
    days_until_exam: int | None = None
    single_paper_mode: bool = False
    summary_line: str
    repetition_note: str | None = None


class PyqCoachOut(BaseModel):
    subject_id: str | None = None
    subject_name: str | None = None
    summary: CoachPaperSummary
    data_warnings: list[CoachDataWarning] = Field(default_factory=list)
    start_here: CoachStartHere
    marks_live: CoachMarksDistribution
    examiner_warnings: list[CoachExaminerWarning] = Field(default_factory=list)
    coaching: CoachPersonalCoaching
    target_minutes_per_mark_by_paper: dict[str, float] = Field(default_factory=dict)


class GamePlanPick(BaseModel):
    topic: str
    why_it_matters: str
    source_basis: Literal["pyq_and_syllabus", "syllabus_inference", "weak_spot", "blind_spot"]
    action_tip: str


class GamePlanOut(BaseModel):
    subject_id: str
    model_used: str
    cached: bool = False
    single_paper_mode: bool = False
    verified_claims_ok: bool = True
    unverified_numbers: list[str] = Field(default_factory=list)
    headline: str
    tonight_order: list[str] = Field(default_factory=list)
    important_topics: list[GamePlanPick] = Field(default_factory=list)
    watch_outs: list[str] = Field(default_factory=list)
    generated_at: datetime
