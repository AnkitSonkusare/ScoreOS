"""Pydantic schemas for the 9-engine PYQ Exam Intelligence System."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

ReviewStatus = Literal["needs_review", "verified", "flagged", "rejected"]
PaperVerificationStatus = Literal["needs_review", "verified", "incomplete", "flagged"]
MistakeCategory = Literal[
    "conceptual",
    "formula",
    "calculation",
    "incomplete_answer",
    "missing_keywords",
    "poor_presentation",
    "time_management",
]


# --- Engine 1: Verification & Review ---

class PyqFieldConfidence(BaseModel):
    question_text: float = 0.8
    marks: float = 0.8
    question_number: float = 0.9
    page_number: float = 0.8
    overall: float = 0.8


class PyqReviewQueueItem(BaseModel):
    id: str
    paper_id: str
    paper_label: str
    document_id: str | None = None
    document_name: str | None = None
    exam_year: int | None = None
    question_number: str
    sub_label: str | None = None
    section: str | None = None
    page_number: int | None = None
    preview_url: str | None = None
    question_text: str
    raw_excerpt: str | None = None
    marks: float | None = None
    question_type: str
    difficulty: str
    cognitive_level: str
    review_status: ReviewStatus = "needs_review"
    extraction_confidence: float = 0.75
    field_confidence: dict[str, float] = Field(default_factory=dict)
    field_warnings: list[str] = Field(default_factory=list)
    unit_id: str | None = None
    topic_id: str | None = None
    mapped_topics: list["PyqTopicMappingOut"] = Field(default_factory=list)


class PyqReviewUpdateRequest(BaseModel):
    review_status: ReviewStatus
    question_text: str | None = Field(None, min_length=3)
    question_number: str | None = Field(None, max_length=24)
    sub_label: str | None = None
    section: str | None = None
    page_number: int | None = None
    marks: float | None = Field(None, ge=0, le=200)
    question_type: str | None = None
    difficulty: str | None = None
    cognitive_level: str | None = None


class PyqPaperVerificationOut(BaseModel):
    paper_id: str
    paper_label: str
    verification_status: PaperVerificationStatus
    completeness_score: int
    total_questions: int
    verified_questions: int
    needs_review_questions: int
    flagged_questions: int
    extracted_marks_sum: float
    total_marks: float | None = None
    issues: list[str] = Field(default_factory=list)


# --- Engine 2: Multi-Topic Syllabus Mapping ---

class PyqTopicMappingOut(BaseModel):
    id: str
    question_id: str
    unit_id: str | None = None
    unit_label: str | None = None
    topic_id: str | None = None
    topic_title: str | None = None
    subtopic_id: str | None = None
    subtopic_title: str | None = None
    is_primary: bool = False
    confidence: float = 0.5
    mapping_source: Literal["auto", "manual"] = "auto"


class PyqTopicMappingInput(BaseModel):
    unit_id: str | None = None
    topic_id: str | None = None
    subtopic_id: str | None = None
    is_primary: bool = False


class PyqMappingHistoryOut(BaseModel):
    id: str
    question_id: str
    action: str
    unit_id: str | None = None
    topic_id: str | None = None
    topic_title: str | None = None
    subtopic_id: str | None = None
    subtopic_title: str | None = None
    source: str
    note: str | None = None
    created_at: datetime


class PyqSetMappingsRequest(BaseModel):
    mappings: list[PyqTopicMappingInput] = Field(default_factory=list)
    note: str | None = None


# --- Engine 3: Duplicate Detection ---

class PyqDuplicateQuestionRef(BaseModel):
    question_id: str
    paper_id: str
    paper_label: str
    document_id: str | None = None
    exam_year: int | None = None
    page_number: int | None = None
    question_number: str
    sub_label: str | None = None
    marks: float | None = None
    question_text: str


class PyqDuplicatePairOut(BaseModel):
    id: str
    match_type: Literal["exact", "near_duplicate", "conceptual"]
    lexical_score: float
    semantic_score: float | None = None
    combined_score: float
    shared_terms: list[str] = Field(default_factory=list)
    question_a: PyqDuplicateQuestionRef
    question_b: PyqDuplicateQuestionRef


# --- Engine 4: 3-Way Syllabus Coverage & Enhanced Frequency ---

class PyqCoverageItem(BaseModel):
    topic_id: str
    topic_title: str
    unit_id: str | None = None
    unit_label: str | None = None
    parent_topic_id: str | None = None
    in_pyq: bool = False
    in_resources: bool = False
    pyq_appearances: int = 0
    pyq_marks_total: float = 0.0
    resource_chunks: int = 0
    bucket: Literal[
        "tested_and_covered",
        "tested_missing_resources",
        "covered_untested",
        "missing_both",
    ]


class PyqUnitCoverageOut(BaseModel):
    unit_id: str
    unit_label: str
    syllabus_topics: int
    pyq_topics: int
    resource_topics: int
    missing_in_resources: list[PyqCoverageItem] = Field(default_factory=list)
    in_resources_untested: list[PyqCoverageItem] = Field(default_factory=list)
    tested_and_covered: list[PyqCoverageItem] = Field(default_factory=list)
    missing_both: list[PyqCoverageItem] = Field(default_factory=list)


class PyqYearTopicCell(BaseModel):
    topic_id: str
    topic_title: str
    by_year: dict[str, int] = Field(default_factory=dict)
    marks_by_year: dict[str, float] = Field(default_factory=dict)


class PyqMarksBucketOut(BaseModel):
    label: str
    count: int
    total_marks: float


# --- Engine 5: Question Evolution & Setter Patterns ---

class PyqEvolutionStep(BaseModel):
    question_id: str
    paper_id: str
    paper_label: str
    exam_year: int | None = None
    question_number: str
    sub_label: str | None = None
    marks: float | None = None
    question_type: str
    cognitive_level: str
    command_word: str | None = None
    question_text: str


class PyqEvolutionChainOut(BaseModel):
    topic_id: str
    topic_title: str
    unit_label: str | None = None
    pattern_kind: Literal[
        "depth_escalation",
        "marks_shift",
        "format_shift",
        "numerical_variation",
        "concept_combination",
        "reworded_repeat",
        "recurring_concept",
    ]
    summary: str
    distinct_papers: int
    steps: list[PyqEvolutionStep] = Field(default_factory=list)


class PyqTopicPairOut(BaseModel):
    topic_a_title: str
    topic_b_title: str
    co_occurrence_count: int
    paper_labels: list[str] = Field(default_factory=list)


class PyqSetterPatternsOut(BaseModel):
    data_sufficiency: Literal["insufficient_data", "limited", "moderate", "strong"]
    papers_analyzed: int
    questions_analyzed: int
    note: str
    command_words: list[dict[str, Any]] = Field(default_factory=list)
    question_types: list[dict[str, Any]] = Field(default_factory=list)
    marks_buckets: list[PyqMarksBucketOut] = Field(default_factory=list)
    theory_pct: float = 0.0
    numerical_applied_pct: float = 0.0
    difficulty_distribution: list[dict[str, Any]] = Field(default_factory=list)
    cognitive_distribution: list[dict[str, Any]] = Field(default_factory=list)
    combined_topics: list[PyqTopicPairOut] = Field(default_factory=list)
    choice_pattern_papers: int = 0
    sections_seen: list[str] = Field(default_factory=list)


# --- Engine 6: Trend Analysis ---

class PyqTopicTrendOut(BaseModel):
    topic_id: str
    topic_title: str
    unit_label: str | None = None
    trajectory: Literal["rising", "consistent", "cooling", "one_off", "insufficient_data"]
    appearances: int
    distinct_papers: int
    years_observed: list[int] = Field(default_factory=list)
    total_marks: float
    avg_marks: float
    early_marks: float | None = None
    recent_marks: float | None = None
    rationale: str


class PyqTrendsOut(BaseModel):
    data_sufficiency: Literal["insufficient_data", "limited", "moderate", "strong"]
    papers_analyzed: int
    years_span: list[int] = Field(default_factory=list)
    note: str
    topic_trends: list[PyqTopicTrendOut] = Field(default_factory=list)
    type_shifts_by_year: dict[str, dict[str, int]] = Field(default_factory=dict)
    marks_matrix: list[PyqYearTopicCell] = Field(default_factory=list)
    evolution_chains: list[PyqEvolutionChainOut] = Field(default_factory=list)
    setter_patterns: PyqSetterPatternsOut


# --- Engine 7: Student Performance & Mistake Memory ---

class PyqPerformanceSummaryOut(BaseModel):
    total_attempts: int = 0
    unique_questions_attempted: int = 0
    avg_score_pct: float | None = None
    avg_time_seconds: float | None = None
    avg_confidence: float | None = None
    mistake_breakdown: list[dict[str, Any]] = Field(default_factory=list)
    topic_mastery: list[dict[str, Any]] = Field(default_factory=list)
    personalized_insights: list[str] = Field(default_factory=list)


# --- Engine 8 & 9: 3-Part Prediction & Preparation Strategy ---

class PyqPredictionEvidence(BaseModel):
    papers_analyzed: int
    appearances: int
    distinct_papers: int
    years_observed: list[int] = Field(default_factory=list)
    marks_distribution: list[float] = Field(default_factory=list)
    confidence_level: Literal["insufficient_data", "low", "medium", "high"]
    missing_data_note: str | None = None


class PyqTopicStrategyItem(BaseModel):
    topic_id: str
    topic_title: str
    unit_label: str | None = None
    # STRICTLY THREE SEPARATE OUTPUTS:
    historical_probability: float | None = None  # None when insufficient_data (<2 papers)
    historical_label: str
    trend_estimate: Literal["rising", "consistent", "cooling", "one_off", "insufficient_data"]
    trend_note: str
    preparation_priority: Literal["High", "Medium", "Low"]
    priority_score: int
    reason: str
    recommended_action: str
    mastery_pct: float | None = None
    dominant_mistake: str | None = None
    in_resources: bool = False
    is_untested_syllabus: bool = False
    evidence: PyqPredictionEvidence


class PyqStrategyOut(BaseModel):
    subject_id: str | None = None
    days_until_exam: int | None = None
    available_study_hours: float | None = None
    data_sufficiency: Literal["insufficient_data", "limited", "moderate", "strong"]
    sufficiency_note: str
    items: list[PyqTopicStrategyItem] = Field(default_factory=list)


# --- Exam Intelligence (LLM Read-Only Narrative) ---

class PyqInsightCard(BaseModel):
    title: str
    detail: str
    cited_refs: list[str] = Field(default_factory=list)
    category: Literal["asked", "pattern", "coverage", "weakness", "action"]


class PyqExamIntelligenceOut(BaseModel):
    subject_id: str
    data_hash: str
    model_used: str
    cached: bool = False
    verified_claims_ok: bool = True
    unverified_numbers: list[str] = Field(default_factory=list)
    data_sufficiency: str
    headline: str
    five_question_brief: dict[str, str] = Field(default_factory=dict)
    cards: list[PyqInsightCard] = Field(default_factory=list)
    generated_at: datetime


# --- Full Unified Exam Intelligence Snapshot ---

class PyqIntelligenceOverviewOut(BaseModel):
    subject_id: str | None = None
    analytics_version: int = 2
    verified_only: bool = False
    data_hash: str
    papers_count: int
    verified_papers_count: int
    questions_count: int
    verified_questions_count: int
    needs_review_count: int
    duplicate_pairs_count: int
    coverage_summary: dict[str, int] = Field(default_factory=dict)
    unit_coverage: list[PyqUnitCoverageOut] = Field(default_factory=list)
    marks_buckets: list[PyqMarksBucketOut] = Field(default_factory=list)
    duplicates: list[PyqDuplicatePairOut] = Field(default_factory=list)
    trends: PyqTrendsOut
    performance: PyqPerformanceSummaryOut
    strategy: PyqStrategyOut
