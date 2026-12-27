from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


ProviderType = Literal[
    "local_fastembed",
    "openai",
    "anthropic",
    "gemini",
    "groq",
    "openrouter",
    "deepseek",
    "mistral",
    "nvidia_nim",
    "ollama",
    "lm_studio",
    "openai_compatible",
]


class ProviderCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    provider_type: ProviderType = "openai_compatible"
    base_url: str = Field(..., min_length=4, max_length=400)
    api_key: str | None = None
    chat_model: str | None = Field(None, max_length=200)
    image_model: str | None = Field(None, max_length=200)
    embedding_model: str | None = Field(None, max_length=200)
    temperature: float = Field(0.3, ge=0.0, le=2.0)
    max_tokens: int = Field(0, ge=0, le=131072)  # 0 = model default / full capacity
    timeout_seconds: int = Field(300, ge=5, le=600)
    is_default_chat: bool = False
    is_default_image: bool = False
    is_default_embedding: bool = False
    is_local: bool = False
    is_enabled: bool = True


class ProviderUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    provider_type: ProviderType | None = None
    base_url: str | None = Field(None, min_length=4, max_length=400)
    api_key: str | None = None  # Omitted preserves existing key; empty string clears
    clear_api_key: bool = False
    chat_model: str | None = Field(None, max_length=200)
    image_model: str | None = Field(None, max_length=200)
    embedding_model: str | None = Field(None, max_length=200)
    temperature: float | None = Field(None, ge=0.0, le=2.0)
    max_tokens: int | None = Field(None, ge=0, le=131072)
    timeout_seconds: int | None = Field(None, ge=5, le=600)
    is_local: bool | None = None
    is_enabled: bool | None = None


class ProviderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    provider_type: str
    base_url: str
    has_api_key: bool
    api_key_hint: str | None = None
    chat_model: str | None
    image_model: str | None = None
    embedding_model: str | None
    temperature: float
    max_tokens: int
    timeout_seconds: int
    is_default_chat: bool
    is_default_image: bool = False
    is_default_embedding: bool
    is_local: bool
    is_enabled: bool
    last_status: str
    last_error: str | None
    last_tested_at: datetime | None
    created_at: datetime
    updated_at: datetime


class SetDefaultProviderRequest(BaseModel):
    role: Literal["chat", "image", "embedding"]


class SlotRoutingOut(BaseModel):
    role: Literal["text", "image", "embedding"]
    provider_id: str | None = None
    provider_name: str | None = None
    model: str | None = None
    is_local: bool = False
    fallback_label: str | None = None
    fallback_provider_id: str | None = None
    fallback_provider_name: str | None = None
    fallback_model: str | None = None
    status: Literal["configured", "local_fallback", "fallback_to_text", "unconfigured"] = "unconfigured"


class SetFallbackRequest(BaseModel):
    role: Literal["chat", "image", "embedding"]
    provider_id: str | None = None


class MessageRefItem(BaseModel):
    kind: Literal["document", "subject", "unit", "topic"]
    id: str
    label: str
    origin: Literal["uploaded", "tagged"] = "tagged"
    meta: str | None = None
    href: str | None = None


class ProviderRoutingSummaryOut(BaseModel):
    text: SlotRoutingOut
    image: SlotRoutingOut
    embedding: SlotRoutingOut
    local_embedding_available: bool
    local_embedding_cached: bool
    local_embedding_model: str


class ProviderTestResult(BaseModel):
    ok: bool
    status: Literal["connected", "error"]
    message: str
    latency_ms: int | None = None
    models_found: int = 0
    chat_ok: bool | None = None
    image_ok: bool | None = None
    embedding_ok: bool | None = None


class ProviderModelsResult(BaseModel):
    models: list[str]
    error: str | None = None


class FetchModelsPreviewRequest(BaseModel):
    base_url: str | None = Field(None, min_length=4, max_length=400)
    api_key: str | None = None
    provider_type: ProviderType | None = None
    provider_id: str | None = None


class ConversationCreate(BaseModel):
    title: str = Field("New Study Session", min_length=1, max_length=250)
    scope_type: Literal["library", "subject", "unit", "topic"] = "library"
    subject_id: str | None = None
    unit_id: str | None = None
    topic_id: str | None = None
    is_pinned: bool | None = None
    teaching_mode: Literal[
        "auto", "concept", "exam", "deep", "revision", "numerical", "doubt", "visual", "socratic"
    ] | None = "auto"
    session_language: str | None = Field(None, max_length=60)


class ConversationUpdate(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=250)
    scope_type: Literal["library", "subject", "unit", "topic"] | None = None
    subject_id: str | None = None
    unit_id: str | None = None
    topic_id: str | None = None
    is_pinned: bool | None = None
    teaching_mode: Literal[
        "auto", "concept", "exam", "deep", "revision", "numerical", "doubt", "visual", "socratic"
    ] | None = None
    session_language: str | None = Field(None, max_length=60)


class CitationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    citation_index: int
    document_id: str | None
    chunk_id: str | None
    filename: str
    subject_name: str | None
    page_number: int | None
    section_title: str | None
    excerpt: str
    score: float | None
    source_type: str


class AttachmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    filename: str
    mime_type: str
    is_image: bool
    url: str


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    conversation_id: str
    role: str
    content: str
    retrieval_mode: str | None
    retrieval_count: int
    model_used: str | None
    provider_name: str | None
    insufficient_context: bool
    error_message: str | None
    duration_ms: int | None = None
    citations: list[CitationOut] = Field(default_factory=list)
    attachments: list[AttachmentOut] = Field(default_factory=list)
    refs: list[MessageRefItem] = Field(default_factory=list)
    created_at: datetime


class ConversationOut(BaseModel):
    id: str
    title: str
    scope_type: str
    subject_id: str | None
    subject_name: str | None = None
    unit_id: str | None = None
    unit_title: str | None = None
    topic_id: str | None
    topic_title: str | None = None
    is_pinned: bool = False
    teaching_mode: str = "auto"
    session_language: str | None = None
    summary_text: str | None = None
    summary_msg_count: int = 0
    message_count: int = 0
    created_at: datetime
    updated_at: datetime


class ConversationDetailOut(ConversationOut):
    messages: list[MessageOut] = Field(default_factory=list)
    exam_hint: str | None = None
    open_gaps_count: int = 0
