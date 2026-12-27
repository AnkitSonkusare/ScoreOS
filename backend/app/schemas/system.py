from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.academic import SubjectOut
from app.schemas.document import DocumentOut, ProcessingJobOut


class ModuleToggleRequest(BaseModel):
    enabled: bool


class LearnerProfileOut(BaseModel):
    display_name: str
    preferred_language: str
    secondary_language: str | None = None
    english_proficiency: str = "comfortable"
    existing_knowledge_level: str = "mixed"
    explanation_complexity: str
    learning_pace: str
    teaching_style: str
    exam_orientation: str
    default_teaching_mode: str = "auto"
    academic_goals: str | None = None
    subject_interests: str | None = None
    global_target_marks: float | None = None
    adaptive_enabled: bool = True
    auto_exam_urgency: bool = True
    llm_gap_extractor_enabled: bool = False
    updated_at: datetime | None = None


class LearnerProfileUpdate(BaseModel):
    display_name: str | None = Field(None, min_length=1, max_length=120)
    preferred_language: str | None = Field(None, min_length=1, max_length=60)
    secondary_language: str | None = Field(None, max_length=60)
    english_proficiency: Literal["basic", "comfortable", "fluent"] | None = None
    existing_knowledge_level: Literal["new_to_subject", "mixed", "strong"] | None = None
    explanation_complexity: Literal["beginner", "intermediate", "advanced", "exam_focused"] | None = None
    learning_pace: Literal["slow", "balanced", "fast"] | None = None
    teaching_style: Literal["concise", "detailed", "step_by_step", "socratic", "examples_first"] | None = None
    exam_orientation: Literal["conceptual", "balanced", "marks_focused"] | None = None
    default_teaching_mode: Literal[
        "auto", "concept", "exam", "deep", "revision", "numerical", "doubt", "visual", "socratic"
    ] | None = None
    academic_goals: str | None = Field(None, max_length=800)
    subject_interests: str | None = Field(None, max_length=500)
    global_target_marks: float | None = Field(None, ge=0, le=100)
    adaptive_enabled: bool | None = None
    auto_exam_urgency: bool | None = None
    llm_gap_extractor_enabled: bool | None = None


class GeneralSettings(BaseModel):
    theme: Literal["light", "dark", "system"] = "light"
    compact_mode: bool = False
    base_system_prompt: str = (
        "You are ScoreOS, a rigorous, encouraging academic study assistant. "
        "Ground answers in retrieved notes when available, cite with `[1]`/`[2]` only, and never fabricate sources."
    )
    onboarding_completed: bool = False


class SettingsResponse(BaseModel):
    general: GeneralSettings
    learner_profile: LearnerProfileOut


class SettingsUpdateRequest(BaseModel):
    general: dict[str, Any] | None = None
    learner_profile: LearnerProfileUpdate | None = None


class ActivityOut(BaseModel):
    id: str
    event_type: str
    entity_type: str | None
    entity_id: str | None
    subject_id: str | None
    title: str
    detail: str | None
    created_at: datetime


class StorageStatsOut(BaseModel):
    data_dir: str
    database_path: str
    uploads_dir: str
    qdrant_dir: str
    backups_dir: str
    database_bytes: int
    uploads_bytes: int
    assets_bytes: int
    qdrant_bytes: int
    backups_bytes: int
    total_bytes: int
    subjects_count: int
    documents_count: int
    chunks_count: int
    embedded_chunks_count: int
    vector_store_status: str
    local_embedding_available: bool = False
    local_embedding_cached: bool = False


class BackupOut(BaseModel):
    filename: str
    size_bytes: int
    created_at: datetime
    download_url: str


class DocTypeCount(BaseModel):
    file_ext: str
    count: int


class DashboardSummaryOut(BaseModel):
    subjects_count: int
    documents_count: int
    indexed_documents_count: int
    processing_documents_count: int
    failed_documents_count: int
    topics_count: int
    completed_topics_count: int
    chunks_count: int
    embedded_chunks_count: int
    current_semester: dict[str, Any] | None
    recent_subjects: list[SubjectOut]
    recent_documents: list[DocumentOut]
    active_jobs: list[ProcessingJobOut]
    recent_activity: list[ActivityOut]
    doc_type_breakdown: list[DocTypeCount]
    ai_chat_configured: bool
    ai_chat_provider_name: str | None
    ai_chat_model: str | None
    embedding_configured: bool
    embedding_provider_name: str | None
    embedding_model: str | None


class HealthOut(BaseModel):
    status: str
    app: str
    version: str
    database_ok: bool
    vector_store_status: str
