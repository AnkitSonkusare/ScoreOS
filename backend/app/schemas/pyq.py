from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

QuestionType = Literal[
    "mcq",
    "definition",
    "short_answer",
    "long_answer",
    "numerical",
    "derivation",
    "diagram",
    "comparison",
    "case_based",
    "programming",
    "explanation",
]
DifficultyLevel = Literal["easy", "medium", "hard"]
CognitiveLevel = Literal["remember", "understand", "apply", "analyze"]
SelfRating = Literal["got_it", "partial", "missed"]
MatchType = Literal["exact", "near_duplicate", "conceptual", "same_type"]


class PyqQuestionDraft(BaseModel):
    question_number: str = Field("Q1", max_length=24)
    sub_label: str | None = Field(None, max_length=16)
    section: str | None = Field(None, max_length=48)
    page_number: int | None = None
    question_text: str = Field(..., min_length=3)
    marks: float | None = Field(None, ge=0, le=200)
    question_type: QuestionType = "short_answer"
    difficulty: DifficultyLevel = "medium"
    cognitive_level: CognitiveLevel = "understand"
    unit_id: str | None = None
    topic_id: str | None = None
    solution_notes: str | None = None


class PyqAuditIssue(BaseModel):
    severity: Literal["error", "warning", "info"] = "warning"
    code: str
    message: str
    question_index: int | None = None
    auto_fixable: bool = False


class PyqDraftOut(BaseModel):
    subject_id: str
    document_id: str | None = None
    document_name: str | None = None
    title: str
    paper_label: str | None = None
    exam_name: str | None = None
    exam_year: int | None = None
    semester_label: str | None = None
    total_marks: float | None = None
    duration_minutes: int | None = None
    instructions: str | None = None
    raw_text: str = ""
    parser_used: str = "local_regex"
    auto_refined: bool = False
    warnings: list[str] = Field(default_factory=list)
    audit_issues: list[PyqAuditIssue] = Field(default_factory=list)
    auto_fixes: list[str] = Field(default_factory=list)
    questions: list[PyqQuestionDraft] = Field(default_factory=list)


class PyqAuditRequest(BaseModel):
    subject_id: str
    title: str = ""
    exam_name: str | None = None
    exam_year: int | None = None
    total_marks: float | None = None
    raw_text: str = ""
    auto_fix: bool = False
    questions: list[PyqQuestionDraft] = Field(default_factory=list)


class PyqAuditResponse(BaseModel):
    draft: PyqDraftOut
    fixes_applied: list[str] = Field(default_factory=list)
    merges_done: int = 0


class PyqRefineRequest(BaseModel):
    subject_id: str
    raw_text: str = Field(..., min_length=10)
    exam_name: str | None = None
    exam_year: int | None = None
    job_id: str | None = None


class PyqCommitRequest(BaseModel):
    subject_id: str
    document_id: str | None = None
    target_paper_id: str | None = None
    title: str = Field(..., min_length=1, max_length=240)
    exam_name: str | None = None
    exam_year: int | None = Field(None, ge=1990, le=2100)
    semester_label: str | None = None
    total_marks: float | None = Field(None, ge=0, le=500)
    duration_minutes: int | None = Field(None, ge=0, le=600)
    instructions: str | None = None
    parser_used: str = "local_regex"
    job_id: str | None = None
    questions: list[PyqQuestionDraft] = Field(default_factory=list)


class PyqPaperOut(BaseModel):
    id: str
    subject_id: str
    subject_name: str | None = None
    document_id: str | None = None
    document_name: str | None = None
    title: str
    paper_label: str | None = None
    exam_name: str | None = None
    exam_year: int | None = None
    semester_label: str | None = None
    total_marks: float | None = None
    duration_minutes: int | None = None
    instructions: str | None = None
    status: str
    parser_used: str
    question_count: int = 0
    embedded_count: int = 0
    extracted_marks_sum: float = 0.0
    printed_marks_sum: float = 0.0
    attemptable_marks: float | None = None
    has_optional_choices: bool = False
    marks_status: str = "unknown"
    choice_summary: str | None = None
    audit_issue_count: int = 0
    audit_issues: list[PyqAuditIssue] = Field(default_factory=list)
    verification_status: str = "needs_review"
    completeness_score: int | None = None
    completeness_issues: list[str] = Field(default_factory=list)
    verified_question_count: int = 0
    needs_review_count: int = 0
    created_at: datetime
    updated_at: datetime


class PyqQuestionOut(BaseModel):
    id: str
    paper_id: str
    paper_title: str | None = None
    paper_label: str | None = None
    exam_name: str | None = None
    exam_year: int | None = None
    document_id: str | None = None
    subject_id: str
    subject_name: str | None = None
    unit_id: str | None = None
    unit_label: str | None = None
    topic_id: str | None = None
    topic_title: str | None = None
    cluster_id: str | None = None
    repeat_count: int = 1
    match_type: str | None = None
    question_number: str
    sub_label: str | None = None
    section: str | None = None
    page_number: int | None = None
    question_text: str
    marks: float | None = None
    question_type: str
    difficulty: str
    cognitive_level: str
    origin: str = "pyq"
    solution_notes: str | None = None
    is_flagged_revision: bool = False
    is_embedded: bool = False
    missed_count: int = 0
    attempt_count: int = 0
    last_rating: str | None = None
    review_status: str = "needs_review"
    extraction_confidence: float | None = None
    field_warnings: list[str] = Field(default_factory=list)
    mapped_topics: list[dict] = Field(default_factory=list)
    created_at: datetime


class PyqQuestionUpdate(BaseModel):
    question_text: str | None = Field(None, min_length=3)
    question_number: str | None = Field(None, max_length=24)
    sub_label: str | None = None
    section: str | None = None
    page_number: int | None = None
    marks: float | None = Field(None, ge=0, le=200)
    question_type: QuestionType | None = None
    difficulty: DifficultyLevel | None = None
    cognitive_level: CognitiveLevel | None = None
    unit_id: str | None = None
    topic_id: str | None = None
    solution_notes: str | None = None
    is_flagged_revision: bool | None = None


class PyqAttemptCreate(BaseModel):
    user_answer: str | None = None
    self_rating: SelfRating
    marks_obtained: float | None = Field(None, ge=0, le=200)
    max_marks: float | None = Field(None, ge=0, le=200)
    time_taken_seconds: int | None = Field(None, ge=0, le=86400)
    is_correct: bool | None = None
    confidence_rating: int | None = Field(None, ge=1, le=5)
    mistake_category: str | None = Field(None, max_length=32)


class PyqAttemptOut(BaseModel):
    id: str
    question_id: str
    user_answer: str | None = None
    self_rating: str
    marks_obtained: float | None = None
    max_marks: float | None = None
    time_taken_seconds: int | None = None
    is_correct: bool | None = None
    confidence_rating: int | None = None
    mistake_category: str | None = None
    attempted_at: datetime
    gap_created: bool = False


class PyqClusterEvidenceItem(BaseModel):
    question_id: str
    paper_id: str
    paper_title: str
    paper_label: str | None = None
    exam_name: str | None = None
    exam_year: int | None = None
    question_number: str
    sub_label: str | None = None
    marks: float | None = None
    page_number: int | None = None
    document_id: str | None = None
    question_text: str


class PyqTopicAppearanceItem(BaseModel):
    question_id: str
    paper_id: str
    paper_label: str
    question_number: str
    sub_label: str | None = None
    marks: float | None = None


class PyqTopicOverlapStat(BaseModel):
    topic_id: str
    topic_title: str
    unit_label: str | None = None
    distinct_papers_count: int
    total_marks: float
    appearances: list[PyqTopicAppearanceItem] = Field(default_factory=list)


class PyqPaperStat(BaseModel):
    paper_id: str
    paper_label: str
    paper_title: str
    question_count: int
    total_marks: float


class PyqClusterOut(BaseModel):
    id: str
    subject_id: str
    subject_name: str | None = None
    canonical_question: str
    match_type: str
    occurrence_count: int
    distinct_papers_count: int = 2
    year_span: str | None = None
    total_marks_seen: float
    questions: list[PyqClusterEvidenceItem] = Field(default_factory=list)


class PyqTopicStat(BaseModel):
    topic_id: str | None = None
    topic_title: str
    unit_label: str | None = None
    question_count: int
    total_marks: float
    latest_year: int | None = None
    repeat_hits: int = 0
    has_open_gap: bool = False
    priority_score: int = 0


class PyqUnitStat(BaseModel):
    unit_id: str | None = None
    unit_label: str
    question_count: int
    total_marks: float


class PyqYearStat(BaseModel):
    year: str
    question_count: int
    total_marks: float


class PyqTypeStat(BaseModel):
    question_type: str
    label: str
    count: int
    total_marks: float


class UntestedTopicItem(BaseModel):
    topic_id: str
    topic_title: str
    unit_id: str
    unit_label: str


class PyqAnalyticsOut(BaseModel):
    subject_id: str | None = None
    papers_count: int
    questions_count: int
    embedded_count: int
    repeated_clusters_count: int
    same_question_clusters_count: int = 0
    same_type_clusters_count: int = 0
    repeated_questions_count: int
    flagged_count: int
    untested_topics_count: int
    priority_note: str = "Historical priority combines frequency, marks, recency, and your open weak spots — not a guarantee."
    by_unit: list[PyqUnitStat] = Field(default_factory=list)
    by_year: list[PyqYearStat] = Field(default_factory=list)
    by_paper: list[PyqPaperStat] = Field(default_factory=list)
    by_type: list[PyqTypeStat] = Field(default_factory=list)
    top_topics: list[PyqTopicStat] = Field(default_factory=list)
    repeated_topics: list[PyqTopicOverlapStat] = Field(default_factory=list)
    untested_topics: list[UntestedTopicItem] = Field(default_factory=list)
    clusters: list[PyqClusterOut] = Field(default_factory=list)
