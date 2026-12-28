"""Upgrade PYQ Intelligence into the 9-engine Exam Intelligence schema.

Strictly additive migration — preserves all existing papers, questions, clusters, and attempts.

Revision ID: 0011_pyq_exam_intelligence
Revises: 0010_pyq_intelligence
Create Date: 2026-12-27
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0011_pyq_exam_intelligence"
down_revision: Union[str, None] = "0010_pyq_intelligence"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_tables(bind: sa.engine.Connection) -> set[str]:
    rows = bind.execute(sa.text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()
    return {r[0] for r in rows}


def _existing_cols(bind: sa.engine.Connection, table: str) -> set[str]:
    rows = bind.execute(sa.text(f"PRAGMA table_info({table})")).fetchall()
    return {r[1] for r in rows}


def upgrade() -> None:
    bind = op.get_bind()
    tables = _existing_tables(bind)

    if "pyq_papers" in tables:
        cols = _existing_cols(bind, "pyq_papers")
        if "verification_status" not in cols:
            op.add_column("pyq_papers", sa.Column("verification_status", sa.String(24), nullable=False, server_default="needs_review"))
            op.create_index("ix_pyq_papers_verification_status", "pyq_papers", ["verification_status"])
        if "completeness_score" not in cols:
            op.add_column("pyq_papers", sa.Column("completeness_score", sa.Integer(), nullable=True))
        if "completeness_issues_json" not in cols:
            op.add_column("pyq_papers", sa.Column("completeness_issues_json", sa.Text(), nullable=False, server_default="[]"))
        if "analytics_version" not in cols:
            op.add_column("pyq_papers", sa.Column("analytics_version", sa.Integer(), nullable=False, server_default="1"))

    if "pyq_questions" in tables:
        cols = _existing_cols(bind, "pyq_questions")
        if "review_status" not in cols:
            op.add_column("pyq_questions", sa.Column("review_status", sa.String(24), nullable=False, server_default="needs_review"))
            op.create_index("ix_pyq_questions_review_status", "pyq_questions", ["review_status"])
        if "extraction_confidence" not in cols:
            op.add_column("pyq_questions", sa.Column("extraction_confidence", sa.Float(), nullable=True))
        if "field_confidence_json" not in cols:
            op.add_column("pyq_questions", sa.Column("field_confidence_json", sa.Text(), nullable=False, server_default="{}"))
        if "field_warnings_json" not in cols:
            op.add_column("pyq_questions", sa.Column("field_warnings_json", sa.Text(), nullable=False, server_default="[]"))
        if "raw_excerpt" not in cols:
            op.add_column("pyq_questions", sa.Column("raw_excerpt", sa.Text(), nullable=True))

    if "pyq_attempts" in tables:
        cols = _existing_cols(bind, "pyq_attempts")
        if "marks_obtained" not in cols:
            op.add_column("pyq_attempts", sa.Column("marks_obtained", sa.Float(), nullable=True))
        if "max_marks" not in cols:
            op.add_column("pyq_attempts", sa.Column("max_marks", sa.Float(), nullable=True))
        if "time_taken_seconds" not in cols:
            op.add_column("pyq_attempts", sa.Column("time_taken_seconds", sa.Integer(), nullable=True))
        if "is_correct" not in cols:
            op.add_column("pyq_attempts", sa.Column("is_correct", sa.Boolean(), nullable=True))
        if "confidence_rating" not in cols:
            op.add_column("pyq_attempts", sa.Column("confidence_rating", sa.Integer(), nullable=True))
        if "mistake_category" not in cols:
            op.add_column("pyq_attempts", sa.Column("mistake_category", sa.String(32), nullable=True))

    if "pyq_question_topics" not in tables:
        op.create_table(
            "pyq_question_topics",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("question_id", sa.String(36), sa.ForeignKey("pyq_questions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("unit_id", sa.String(36), sa.ForeignKey("syllabus_units.id", ondelete="SET NULL"), nullable=True),
            sa.Column("topic_id", sa.String(36), sa.ForeignKey("syllabus_topics.id", ondelete="SET NULL"), nullable=True),
            sa.Column("subtopic_id", sa.String(36), sa.ForeignKey("syllabus_topics.id", ondelete="SET NULL"), nullable=True),
            sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("confidence", sa.Float(), nullable=False, server_default="0.5"),
            sa.Column("mapping_source", sa.String(16), nullable=False, server_default="auto"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_pyq_question_topics_question_id", "pyq_question_topics", ["question_id"])
        op.create_index("ix_pyq_question_topics_unit_id", "pyq_question_topics", ["unit_id"])
        op.create_index("ix_pyq_question_topics_topic_id", "pyq_question_topics", ["topic_id"])
        op.create_index("ix_pyq_question_topics_subtopic_id", "pyq_question_topics", ["subtopic_id"])

        # Backfill existing single topic_id/unit_id mappings into pyq_question_topics cleanly
        if "pyq_questions" in tables:
            now_iso = datetime.now(timezone.utc).isoformat()
            qrows = bind.execute(
                sa.text("SELECT id, unit_id, topic_id FROM pyq_questions WHERE unit_id IS NOT NULL OR topic_id IS NOT NULL")
            ).fetchall()
            for qid, uid, tid in qrows:
                bind.execute(
                    sa.text(
                        "INSERT INTO pyq_question_topics (id, question_id, unit_id, topic_id, subtopic_id, is_primary, confidence, mapping_source, created_at) "
                        "VALUES (:id, :qid, :uid, :tid, NULL, 1, 0.75, 'auto', :ts)"
                    ),
                    {"id": str(uuid.uuid4()), "qid": qid, "uid": uid, "tid": tid, "ts": now_iso},
                )

    if "pyq_mapping_history" not in tables:
        op.create_table(
            "pyq_mapping_history",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("question_id", sa.String(36), sa.ForeignKey("pyq_questions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("action", sa.String(24), nullable=False),
            sa.Column("unit_id", sa.String(36), nullable=True),
            sa.Column("topic_id", sa.String(36), nullable=True),
            sa.Column("subtopic_id", sa.String(36), nullable=True),
            sa.Column("previous_topic_id", sa.String(36), nullable=True),
            sa.Column("source", sa.String(16), nullable=False, server_default="manual"),
            sa.Column("note", sa.String(240), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_pyq_mapping_history_question_id", "pyq_mapping_history", ["question_id"])

    if "pyq_duplicate_pairs" not in tables:
        op.create_table(
            "pyq_duplicate_pairs",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("subject_id", sa.String(36), sa.ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("question_a_id", sa.String(36), sa.ForeignKey("pyq_questions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("question_b_id", sa.String(36), sa.ForeignKey("pyq_questions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("match_type", sa.String(24), nullable=False),
            sa.Column("lexical_score", sa.Float(), nullable=False, server_default="0"),
            sa.Column("semantic_score", sa.Float(), nullable=True),
            sa.Column("combined_score", sa.Float(), nullable=False, server_default="0"),
            sa.Column("shared_terms_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_pyq_duplicate_pairs_subject_id", "pyq_duplicate_pairs", ["subject_id"])
        op.create_index("ix_pyq_duplicate_pairs_qa", "pyq_duplicate_pairs", ["question_a_id"])
        op.create_index("ix_pyq_duplicate_pairs_qb", "pyq_duplicate_pairs", ["question_b_id"])

    if "pyq_analytics_snapshots" not in tables:
        op.create_table(
            "pyq_analytics_snapshots",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("subject_id", sa.String(36), sa.ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("analytics_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("data_hash", sa.String(64), nullable=False),
            sa.Column("verified_only", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("payload_json", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_pyq_snapshots_subject_id", "pyq_analytics_snapshots", ["subject_id"])
        op.create_index("ix_pyq_snapshots_hash", "pyq_analytics_snapshots", ["data_hash"])

    if "pyq_insights_cache" not in tables:
        op.create_table(
            "pyq_insights_cache",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("subject_id", sa.String(36), sa.ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("data_hash", sa.String(64), nullable=False),
            sa.Column("model_used", sa.String(120), nullable=False),
            sa.Column("summary_json", sa.Text(), nullable=False),
            sa.Column("verified_claims_ok", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("unverified_numbers_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_pyq_insights_subject_id", "pyq_insights_cache", ["subject_id"])
        op.create_index("ix_pyq_insights_hash", "pyq_insights_cache", ["data_hash"])

    # Mark existing questions with text & marks gently with sensible confidence scores
    if "pyq_questions" in tables:
        bind.execute(
            sa.text(
                "UPDATE pyq_questions SET extraction_confidence = CASE "
                "WHEN marks IS NOT NULL AND page_number IS NOT NULL THEN 0.86 "
                "WHEN marks IS NOT NULL THEN 0.78 "
                "ELSE 0.62 END "
                "WHERE extraction_confidence IS NULL"
            )
        )


def downgrade() -> None:
    op.drop_table("pyq_insights_cache")
    op.drop_table("pyq_analytics_snapshots")
    op.drop_table("pyq_duplicate_pairs")
    op.drop_table("pyq_mapping_history")
    op.drop_table("pyq_question_topics")
