from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Semester(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "semesters"

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    academic_year: Mapped[str | None] = mapped_column(String(40), nullable=True)
    is_current: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    subjects: Mapped[list["Subject"]] = relationship(
        back_populates="semester", passive_deletes=True
    )


class Subject(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "subjects"

    semester_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("semesters.id", ondelete="SET NULL"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    color_token: Mapped[str] = mapped_column(String(32), default="cobalt", nullable=False)
    credits: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_marks: Mapped[float | None] = mapped_column(Float, nullable=True)
    internal_marks_max: Mapped[float | None] = mapped_column(Float, nullable=True)
    external_marks_max: Mapped[float | None] = mapped_column(Float, nullable=True)
    exam_date: Mapped[str | None] = mapped_column(String(32), nullable=True)
    exam_info: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_marks: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_accessed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    semester: Mapped[Semester | None] = relationship(back_populates="subjects")
    units: Mapped[list["SyllabusUnit"]] = relationship(
        back_populates="subject",
        cascade="all, delete-orphan",
        order_by="SyllabusUnit.sort_order, SyllabusUnit.unit_number",
    )


class SyllabusUnit(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "syllabus_units"

    subject_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    unit_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    weightage: Mapped[float | None] = mapped_column(Float, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    subject: Mapped[Subject] = relationship(back_populates="units")
    topics: Mapped[list["SyllabusTopic"]] = relationship(
        back_populates="unit",
        cascade="all, delete-orphan",
        order_by="SyllabusTopic.sort_order, SyllabusTopic.created_at",
    )


class SyllabusTopic(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "syllabus_topics"

    subject_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    unit_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("syllabus_units.id", ondelete="CASCADE"), nullable=False, index=True
    )
    parent_topic_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("syllabus_topics.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="not_started", nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_studied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    unit: Mapped[SyllabusUnit] = relationship(back_populates="topics")
