from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utc_now


class SubjectLearningProfile(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Optional per-subject overrides on top of the global LearnerProfile."""

    __tablename__ = "subject_learning_profiles"
    __table_args__ = (UniqueConstraint("subject_id", name="uq_subject_learning_profile_subject"),)

    subject_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    preferred_language: Mapped[str | None] = mapped_column(String(60), nullable=True)
    explanation_complexity: Mapped[str | None] = mapped_column(String(32), nullable=True)
    learning_pace: Mapped[str | None] = mapped_column(String(24), nullable=True)
    teaching_style: Mapped[str | None] = mapped_column(String(32), nullable=True)
    exam_orientation: Mapped[str | None] = mapped_column(String(32), nullable=True)
    default_teaching_mode: Mapped[str | None] = mapped_column(String(24), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class KnowledgeGap(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Tracks distinct notes-missing and student-understanding gaps per subject/topic."""

    __tablename__ = "knowledge_gaps"

    subject_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("subjects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    unit_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("syllabus_units.id", ondelete="SET NULL"), nullable=True
    )
    topic_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("syllabus_topics.id", ondelete="SET NULL"), nullable=True, index=True
    )
    gap_type: Mapped[str] = mapped_column(String(24), default="understanding", nullable=False, index=True)
    concept: Mapped[str] = mapped_column(String(240), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(32), default="chat_confusion", nullable=False)
    severity: Mapped[str] = mapped_column(String(16), default="medium", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="open", nullable=False, index=True)
    hit_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LearningSignal(Base, UUIDPrimaryKeyMixin):
    """Continuous evidence stream powering transparent Suggest-then-Apply adaptations."""

    __tablename__ = "learning_signals"

    subject_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("subjects.id", ondelete="SET NULL"), nullable=True, index=True
    )
    topic_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("syllabus_topics.id", ondelete="SET NULL"), nullable=True
    )
    conversation_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    message_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    signal_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    value_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )


class AdaptationSuggestion(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Evidence-backed preference suggestion awaiting student approval in Settings."""

    __tablename__ = "adaptation_suggestions"

    subject_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("subjects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    target_field: Mapped[str] = mapped_column(String(48), nullable=False)
    suggested_value: Mapped[str] = mapped_column(String(80), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False, index=True)


class UsageEvent(Base, UUIDPrimaryKeyMixin):
    """Local telemetry for real/estimated token consumption, latency, and active study time."""

    __tablename__ = "usage_events"

    purpose: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    provider_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    model: Mapped[str | None] = mapped_column(String(200), nullable=True, index=True)
    is_local: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    subject_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("subjects.id", ondelete="SET NULL"), nullable=True, index=True
    )
    conversation_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tokens_estimated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )
