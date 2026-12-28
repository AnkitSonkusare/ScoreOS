from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utc_now


class PyqPaper(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "pyq_papers"

    subject_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    document_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    exam_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    exam_year: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    semester_label: Mapped[str | None] = mapped_column(String(80), nullable=True)
    total_marks: Mapped[float | None] = mapped_column(Float, nullable=True)
    duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="verified", nullable=False)
    parser_used: Mapped[str] = mapped_column(String(48), default="local_regex", nullable=False)

    # Paper-level verification & completeness tracking
    verification_status: Mapped[str] = mapped_column(String(24), default="needs_review", nullable=False, index=True)
    completeness_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completeness_issues_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    analytics_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    questions: Mapped[list["PyqQuestion"]] = relationship(
        back_populates="paper",
        cascade="all, delete-orphan",
        order_by="PyqQuestion.page_number, PyqQuestion.sort_order",
    )


class PyqCluster(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "pyq_clusters"

    subject_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    canonical_question: Mapped[str] = mapped_column(Text, nullable=False)
    match_type: Mapped[str] = mapped_column(String(24), default="exact", nullable=False)
    occurrence_count: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    year_span: Mapped[str | None] = mapped_column(String(64), nullable=True)
    total_marks_seen: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)


class PyqQuestion(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "pyq_questions"

    paper_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("pyq_papers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    subject_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    unit_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("syllabus_units.id", ondelete="SET NULL"), nullable=True, index=True
    )
    topic_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("syllabus_topics.id", ondelete="SET NULL"), nullable=True, index=True
    )
    cluster_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("pyq_clusters.id", ondelete="SET NULL"), nullable=True, index=True
    )
    question_number: Mapped[str] = mapped_column(String(24), default="Q1", nullable=False)
    sub_label: Mapped[str | None] = mapped_column(String(16), nullable=True)
    section: Mapped[str | None] = mapped_column(String(48), nullable=True)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    marks: Mapped[float | None] = mapped_column(Float, nullable=True)
    question_type: Mapped[str] = mapped_column(String(28), default="short_answer", nullable=False, index=True)
    difficulty: Mapped[str] = mapped_column(String(16), default="medium", nullable=False)
    cognitive_level: Mapped[str] = mapped_column(String(24), default="understand", nullable=False)
    origin: Mapped[str] = mapped_column(String(20), default="pyq", nullable=False)
    solution_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_flagged_revision: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    is_embedded: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    embedding_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    missed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Extraction verification metadata
    review_status: Mapped[str] = mapped_column(String(24), default="needs_review", nullable=False, index=True)
    extraction_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    field_confidence_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    field_warnings_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    raw_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)

    paper: Mapped[PyqPaper] = relationship(back_populates="questions")
    attempts: Mapped[list["PyqAttempt"]] = relationship(
        back_populates="question",
        cascade="all, delete-orphan",
        order_by="PyqAttempt.attempted_at.desc()",
    )
    topic_mappings: Mapped[list["PyqQuestionTopic"]] = relationship(
        back_populates="question",
        cascade="all, delete-orphan",
        order_by="PyqQuestionTopic.is_primary.desc(), PyqQuestionTopic.created_at",
    )


class PyqQuestionTopic(Base, UUIDPrimaryKeyMixin):
    """Many-to-many mapping supporting compound multi-topic & subtopic assignments."""

    __tablename__ = "pyq_question_topics"
    __table_args__ = (
        UniqueConstraint("question_id", "unit_id", "topic_id", "subtopic_id", name="uq_pyq_q_topic_map"),
    )

    question_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("pyq_questions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    unit_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("syllabus_units.id", ondelete="SET NULL"), nullable=True, index=True
    )
    topic_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("syllabus_topics.id", ondelete="SET NULL"), nullable=True, index=True
    )
    subtopic_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("syllabus_topics.id", ondelete="SET NULL"), nullable=True, index=True
    )
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.5, nullable=False)
    mapping_source: Mapped[str] = mapped_column(String(16), default="auto", nullable=False)  # auto | manual
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    question: Mapped[PyqQuestion] = relationship(back_populates="topic_mappings")


class PyqMappingHistory(Base, UUIDPrimaryKeyMixin):
    """Audit trail tracking automatic and manual syllabus mapping changes."""

    __tablename__ = "pyq_mapping_history"

    question_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("pyq_questions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    action: Mapped[str] = mapped_column(String(24), nullable=False)  # added | removed | set_primary | auto_mapped
    unit_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    topic_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    subtopic_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    previous_topic_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="manual", nullable=False)  # auto | manual
    note: Mapped[str | None] = mapped_column(String(240), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class PyqDuplicatePair(Base, UUIDPrimaryKeyMixin):
    """Explainable pairwise duplicate evidence (strictly cross-paper, separate from topic trends)."""

    __tablename__ = "pyq_duplicate_pairs"
    __table_args__ = (
        UniqueConstraint("question_a_id", "question_b_id", name="uq_pyq_dup_pair"),
    )

    subject_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question_a_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("pyq_questions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question_b_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("pyq_questions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    match_type: Mapped[str] = mapped_column(String(24), nullable=False)  # exact | near_duplicate | conceptual
    lexical_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    semantic_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    combined_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    shared_terms_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class PyqAttempt(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "pyq_attempts"

    question_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("pyq_questions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    self_rating: Mapped[str] = mapped_column(String(16), default="partial", nullable=False)
    marks_obtained: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_marks: Mapped[float | None] = mapped_column(Float, nullable=True)
    time_taken_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_correct: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    confidence_rating: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1-5
    mistake_category: Mapped[str | None] = mapped_column(String(32), nullable=True)
    attempted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )

    question: Mapped[PyqQuestion] = relationship(back_populates="attempts")


class PyqAnalyticsSnapshot(Base, UUIDPrimaryKeyMixin):
    """Versioned analytics snapshot for reproducible metrics & fast cache invalidation."""

    __tablename__ = "pyq_analytics_snapshots"

    subject_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    analytics_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    data_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    verified_only: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class PyqInsightsCache(Base, UUIDPrimaryKeyMixin):
    """Evidence-backed Exam Intelligence LLM cache keyed by exact deterministic data_hash."""

    __tablename__ = "pyq_insights_cache"

    subject_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    data_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    model_used: Mapped[str] = mapped_column(String(120), nullable=False)
    summary_json: Mapped[str] = mapped_column(Text, nullable=False)
    verified_claims_ok: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    unverified_numbers_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
