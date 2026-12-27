from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

TeachingMode = Literal[
    "auto",
    "concept",
    "exam",
    "deep",
    "revision",
    "numerical",
    "doubt",
    "visual",
    "socratic",
]

ComplexityLevel = Literal["beginner", "intermediate", "advanced", "exam_focused"]
PaceLevel = Literal["slow", "balanced", "fast"]
TeachingStyle = Literal["concise", "detailed", "step_by_step", "socratic", "examples_first"]
ExamOrientation = Literal["conceptual", "balanced", "marks_focused"]
EnglishProficiency = Literal["basic", "comfortable", "fluent"]
KnowledgeLevel = Literal["new_to_subject", "mixed", "strong"]

GapType = Literal["understanding", "notes_missing"]
GapStatus = Literal["open", "improving", "resolved", "dismissed"]
GapSeverity = Literal["low", "medium", "high"]

FeedbackSignalType = Literal[
    "feedback_helpful",
    "feedback_simpler",
    "feedback_too_fast",
    "feedback_more_examples",
    "feedback_exam_answer",
    "feedback_detailed",
    "feedback_concise",
    "feedback_visual",
    "mode_switch",
    "language_switch",
]


class AdaptiveProfileOut(BaseModel):
    display_name: str
    preferred_language: str
    secondary_language: str | None = None
    english_proficiency: str = "comfortable"
    existing_knowledge_level: str = "mixed"
    explanation_complexity: str = "intermediate"
    learning_pace: str = "balanced"
    teaching_style: str = "step_by_step"
    exam_orientation: str = "balanced"
    default_teaching_mode: str = "auto"
    academic_goals: str | None = None
    subject_interests: str | None = None
    global_target_marks: float | None = None
    adaptive_enabled: bool = True
    auto_exam_urgency: bool = True
    llm_gap_extractor_enabled: bool = False
    updated_at: datetime | None = None


class AdaptiveProfileUpdate(BaseModel):
    display_name: str | None = Field(None, min_length=1, max_length=120)
    preferred_language: str | None = Field(None, min_length=1, max_length=60)
    secondary_language: str | None = Field(None, max_length=60)
    english_proficiency: EnglishProficiency | None = None
    existing_knowledge_level: KnowledgeLevel | None = None
    explanation_complexity: ComplexityLevel | None = None
    learning_pace: PaceLevel | None = None
    teaching_style: TeachingStyle | None = None
    exam_orientation: ExamOrientation | None = None
    default_teaching_mode: TeachingMode | None = None
    academic_goals: str | None = Field(None, max_length=800)
    subject_interests: str | None = Field(None, max_length=500)
    global_target_marks: float | None = Field(None, ge=0, le=100)
    adaptive_enabled: bool | None = None
    auto_exam_urgency: bool | None = None
    llm_gap_extractor_enabled: bool | None = None


class SubjectProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    subject_id: str
    subject_name: str | None = None
    preferred_language: str | None = None
    explanation_complexity: str | None = None
    learning_pace: str | None = None
    teaching_style: str | None = None
    exam_orientation: str | None = None
    default_teaching_mode: str | None = None
    notes: str | None = None
    updated_at: datetime


class SubjectProfileUpsert(BaseModel):
    preferred_language: str | None = Field(None, max_length=60)
    explanation_complexity: ComplexityLevel | None = None
    learning_pace: PaceLevel | None = None
    teaching_style: TeachingStyle | None = None
    exam_orientation: ExamOrientation | None = None
    default_teaching_mode: TeachingMode | None = None
    notes: str | None = Field(None, max_length=600)


class KnowledgeGapOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    subject_id: str | None = None
    subject_name: str | None = None
    unit_id: str | None = None
    topic_id: str | None = None
    topic_title: str | None = None
    gap_type: str
    concept: str
    description: str | None = None
    source: str
    severity: str
    status: str
    hit_count: int
    last_seen_at: datetime
    resolved_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class KnowledgeGapCreate(BaseModel):
    subject_id: str | None = None
    unit_id: str | None = None
    topic_id: str | None = None
    gap_type: GapType = "understanding"
    concept: str = Field(..., min_length=2, max_length=240)
    description: str | None = Field(None, max_length=800)
    severity: GapSeverity = "medium"


class KnowledgeGapUpdate(BaseModel):
    concept: str | None = Field(None, min_length=2, max_length=240)
    description: str | None = Field(None, max_length=800)
    severity: GapSeverity | None = None
    status: GapStatus | None = None


class AdaptationSuggestionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    subject_id: str | None = None
    subject_name: str | None = None
    target_field: str
    suggested_value: str
    current_value: str | None = None
    reason: str
    evidence_count: int
    status: str
    created_at: datetime


class SignalCreate(BaseModel):
    signal_type: FeedbackSignalType
    subject_id: str | None = None
    topic_id: str | None = None
    conversation_id: str | None = None
    message_id: str | None = None
    concept: str | None = Field(None, max_length=240)
    value: dict[str, Any] = Field(default_factory=dict)


class SignalActionResult(BaseModel):
    recorded: bool
    signal_type: str
    new_suggestions: int = 0
    gap_updated: bool = False
    message: str


class SignalCountItem(BaseModel):
    signal_type: str
    label: str
    count: int
    category: Literal["positive", "pace", "style", "confusion", "quiz", "navigation"]


class ObservedPreferenceInsight(BaseModel):
    dimension: str
    top_signal: str
    score_pct: int
    evidence_count: int


class AdaptiveOverviewOut(BaseModel):
    profile: AdaptiveProfileOut
    subject_profiles: list[SubjectProfileOut]
    pending_suggestions: list[AdaptationSuggestionOut]
    open_gaps_count: int
    notes_gaps_count: int
    resolved_gaps_count: int
    total_signals_30d: int
    signal_counts: list[SignalCountItem]
    observed_insights: list[ObservedPreferenceInsight]
    prompt_preview: str
    prompt_token_estimate: int
    active_exam_hint: str | None = None
    preview_subject_id: str | None = None
    preview_subject_name: str | None = None


class AdaptiveResetRequest(BaseModel):
    include_manual_gaps: bool = False


class AdaptiveResetResult(BaseModel):
    signals_deleted: int
    suggestions_deleted: int
    gaps_deleted: int


# --- Usage & Tokens History ---

class UsagePurposeBreakdown(BaseModel):
    purpose: str
    label: str
    calls: int
    input_tokens: int
    output_tokens: int
    total_tokens: int
    estimated_calls: int
    duration_ms: int


class UsageModelBreakdown(BaseModel):
    provider_name: str
    model: str
    is_local: bool
    calls: int
    input_tokens: int
    output_tokens: int
    total_tokens: int
    avg_duration_ms: int
    estimated_calls: int


class UsageSubjectBreakdown(BaseModel):
    subject_id: str | None
    subject_name: str
    total_tokens: int
    messages_count: int
    conversations_count: int
    open_gaps_count: int


class UsageDailyPoint(BaseModel):
    date: str  # YYYY-MM-DD
    tokens: int
    ai_calls: int


class UsageHistoryItem(BaseModel):
    id: str
    purpose: str
    label: str
    provider_name: str
    model: str
    is_local: bool
    subject_name: str | None = None
    input_tokens: int
    output_tokens: int
    total_tokens: int
    tokens_estimated: bool
    duration_ms: int
    created_at: datetime


class UsageStatsOut(BaseModel):
    window_days: int
    total_tokens: int
    input_tokens: int
    output_tokens: int
    exact_token_calls: int
    estimated_token_calls: int
    total_ai_calls: int
    total_ai_latency_ms: int
    avg_chat_latency_ms: int
    total_doc_processing_ms: int
    conversations_count: int
    user_messages_count: int
    assistant_messages_count: int
    documents_count: int
    pages_parsed_count: int
    by_purpose: list[UsagePurposeBreakdown]
    by_model: list[UsageModelBreakdown]
    by_subject: list[UsageSubjectBreakdown]
    daily_series: list[UsageDailyPoint]
    recent_history: list[UsageHistoryItem] = Field(default_factory=list)
