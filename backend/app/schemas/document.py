from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


DocumentCategory = Literal[
    "syllabus",
    "lecture_notes",
    "textbook",
    "reference_book",
    "pyq",
    "assignment",
    "question_bank",
    "handwritten_notes",
    "presentation",
    "other",
]

ProcessingStatus = Literal[
    "uploaded",
    "queued",
    "processing",
    "extracting",
    "chunking",
    "indexing",
    "completed",
    "failed",
]

EmbeddingStatus = Literal[
    "pending",
    "completed",
    "skipped_no_provider",
    "failed",
    "stale",
]


class DocumentUpdate(BaseModel):
    original_filename: str | None = Field(None, min_length=1, max_length=300)
    subject_id: str | None = None
    unit_id: str | None = None
    topic_id: str | None = None
    category: DocumentCategory | None = None


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    subject_id: str | None
    subject_name: str | None = None
    unit_id: str | None
    topic_id: str | None
    original_filename: str
    mime_type: str
    file_ext: str
    file_size: int
    sha256_hash: str
    category: str
    page_count: int
    word_count: int
    chunk_count: int
    asset_count: int
    status: str
    progress: int
    embedding_status: str
    vision_used: bool = False
    vision_engine: str | None = None
    error_message: str | None
    warnings: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    uploaded_at: datetime
    processed_at: datetime | None
    processing_ms: int | None = None
    updated_at: datetime


class DocumentUploadItemResult(BaseModel):
    filename: str
    status: Literal["accepted", "duplicate", "rejected"]
    document: DocumentOut | None = None
    duplicate_of_id: str | None = None
    message: str | None = None


class DocumentUploadResponse(BaseModel):
    results: list[DocumentUploadItemResult]
    accepted_count: int
    duplicate_count: int
    rejected_count: int


class DocumentListResponse(BaseModel):
    items: list[DocumentOut]
    total: int
    limit: int
    offset: int


class DocumentPageOut(BaseModel):
    id: str
    page_number: int
    text_content: str
    tables: list[dict[str, Any]] = Field(default_factory=list)
    preview_url: str | None = None
    extraction_method: str
    confidence: float | None = None
    has_images: bool
    has_tables: bool
    duration_ms: int | None = None
    error_message: str | None = None


class DocumentAssetOut(BaseModel):
    id: str
    page_number: int | None
    asset_type: str
    mime_type: str
    width: int | None
    height: int | None
    caption: str | None
    url: str


class DocumentChunkOut(BaseModel):
    id: str
    page_number: int | None
    chunk_index: int
    section_title: str | None
    chunk_type: str
    content: str
    token_estimate: int
    is_embedded: bool
    embedding_model: str | None


class ProcessingJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    document_id: str
    document_name: str | None = None
    job_type: str
    status: str
    progress: int
    stage_message: str | None
    error_message: str | None
    attempts: int
    started_at: datetime | None
    completed_at: datetime | None
    duration_ms: int | None = None
    created_at: datetime
    updated_at: datetime
