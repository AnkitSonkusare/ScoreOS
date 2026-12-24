from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, UUIDPrimaryKeyMixin, utc_now


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class LearnerProfile(Base):
    """Stores explicit preferences now; prepared for Phase 2 adaptive engine."""

    __tablename__ = "learner_profile"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default="default")
    display_name: Mapped[str] = mapped_column(String(120), default="Student", nullable=False)
    preferred_language: Mapped[str] = mapped_column(String(60), default="English", nullable=False)
    secondary_language: Mapped[str | None] = mapped_column(String(60), nullable=True)
    explanation_complexity: Mapped[str] = mapped_column(String(32), default="intermediate", nullable=False)
    learning_pace: Mapped[str] = mapped_column(String(24), default="balanced", nullable=False)
    teaching_style: Mapped[str] = mapped_column(String(32), default="step_by_step", nullable=False)
    exam_orientation: Mapped[str] = mapped_column(String(32), default="balanced", nullable=False)
    observed_patterns_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class ModuleState(Base):
    __tablename__ = "module_states"

    module_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    config_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class ActivityLog(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "activity_logs"

    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    subject_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )
