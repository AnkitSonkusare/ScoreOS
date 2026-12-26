from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=1000)
    subject_id: str | None = None
    unit_id: str | None = None
    topic_id: str | None = None
    category: str | None = None
    file_ext: str | None = None
    mode: Literal["hybrid", "keyword", "semantic"] = "hybrid"
    top_k: int = Field(8, ge=1, le=30)


class RetrievedChunkOut(BaseModel):
    chunk_id: str
    document_id: str
    filename: str
    subject_id: str | None = None
    subject_name: str | None = None
    unit_id: str | None = None
    topic_id: str | None = None
    page_number: int | None = None
    section_title: str | None = None
    chunk_type: str = "text"
    content: str
    excerpt: str
    score: float
    keyword_score: float | None = None
    vector_score: float | None = None
    source_type: Literal["hybrid", "vector", "keyword"]


class RetrievalInfo(BaseModel):
    mode_used: Literal["hybrid", "fts5_only", "vector_only", "none"]
    semantic_available: bool
    semantic_reason: str | None = None
    total_candidates: int = 0
    returned_count: int = 0
    best_vector_score: float | None = None
    low_confidence: bool = False


class SearchResponse(BaseModel):
    query: str
    results: list[RetrievedChunkOut]
    retrieval_info: RetrievalInfo


class QuickSearchItem(BaseModel):
    id: str
    type: Literal[
        "page",
        "action",
        "semester",
        "subject",
        "unit",
        "topic",
        "document",
        "content",
        "conversation",
        "message",
        "provider",
        "module",
        "backup",
    ]
    title: str
    subtitle: str | None = None
    href: str
    meta: str | None = None


class QuickSearchResponse(BaseModel):
    query: str
    subjects: list[QuickSearchItem] = Field(default_factory=list)
    topics: list[QuickSearchItem] = Field(default_factory=list)
    documents: list[QuickSearchItem] = Field(default_factory=list)
    content_hits: list[QuickSearchItem] = Field(default_factory=list)
    semesters: list[QuickSearchItem] = Field(default_factory=list)
    units: list[QuickSearchItem] = Field(default_factory=list)
    conversations: list[QuickSearchItem] = Field(default_factory=list)
    messages: list[QuickSearchItem] = Field(default_factory=list)
    providers: list[QuickSearchItem] = Field(default_factory=list)
    modules: list[QuickSearchItem] = Field(default_factory=list)
    backups: list[QuickSearchItem] = Field(default_factory=list)
