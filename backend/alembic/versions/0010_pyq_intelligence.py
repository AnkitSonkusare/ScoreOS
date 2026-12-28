"""Add PYQ Intelligence tables (pyq_papers, pyq_clusters, pyq_questions, pyq_attempts).

Revision ID: 0010_pyq_intelligence
Revises: 0009_drop_quiz_checks
Create Date: 2026-12-27
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0010_pyq_intelligence"
down_revision: Union[str, None] = "0009_drop_quiz_checks"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_tables(bind: sa.engine.Connection) -> set[str]:
    rows = bind.execute(sa.text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()
    return {r[0] for r in rows}


def upgrade() -> None:
    bind = op.get_bind()
    tables = _existing_tables(bind)

    if "pyq_papers" not in tables:
        op.create_table(
            "pyq_papers",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("subject_id", sa.String(36), sa.ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="SET NULL"), nullable=True),
            sa.Column("title", sa.String(240), nullable=False),
            sa.Column("exam_name", sa.String(120), nullable=True),
            sa.Column("exam_year", sa.Integer(), nullable=True),
            sa.Column("semester_label", sa.String(80), nullable=True),
            sa.Column("total_marks", sa.Float(), nullable=True),
            sa.Column("duration_minutes", sa.Integer(), nullable=True),
            sa.Column("instructions", sa.Text(), nullable=True),
            sa.Column("status", sa.String(20), nullable=False, server_default="verified"),
            sa.Column("parser_used", sa.String(48), nullable=False, server_default="local_regex"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_pyq_papers_subject_id", "pyq_papers", ["subject_id"])
        op.create_index("ix_pyq_papers_document_id", "pyq_papers", ["document_id"])
        op.create_index("ix_pyq_papers_exam_year", "pyq_papers", ["exam_year"])

    if "pyq_clusters" not in tables:
        op.create_table(
            "pyq_clusters",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("subject_id", sa.String(36), sa.ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("canonical_question", sa.Text(), nullable=False),
            sa.Column("match_type", sa.String(24), nullable=False, server_default="exact"),
            sa.Column("occurrence_count", sa.Integer(), nullable=False, server_default="2"),
            sa.Column("year_span", sa.String(64), nullable=True),
            sa.Column("total_marks_seen", sa.Float(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_pyq_clusters_subject_id", "pyq_clusters", ["subject_id"])

    if "pyq_questions" not in tables:
        op.create_table(
            "pyq_questions",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("paper_id", sa.String(36), sa.ForeignKey("pyq_papers.id", ondelete="CASCADE"), nullable=False),
            sa.Column("subject_id", sa.String(36), sa.ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("unit_id", sa.String(36), sa.ForeignKey("syllabus_units.id", ondelete="SET NULL"), nullable=True),
            sa.Column("topic_id", sa.String(36), sa.ForeignKey("syllabus_topics.id", ondelete="SET NULL"), nullable=True),
            sa.Column("cluster_id", sa.String(36), sa.ForeignKey("pyq_clusters.id", ondelete="SET NULL"), nullable=True),
            sa.Column("question_number", sa.String(24), nullable=False, server_default="Q1"),
            sa.Column("sub_label", sa.String(16), nullable=True),
            sa.Column("section", sa.String(48), nullable=True),
            sa.Column("page_number", sa.Integer(), nullable=True),
            sa.Column("question_text", sa.Text(), nullable=False),
            sa.Column("marks", sa.Float(), nullable=True),
            sa.Column("question_type", sa.String(28), nullable=False, server_default="short_answer"),
            sa.Column("difficulty", sa.String(16), nullable=False, server_default="medium"),
            sa.Column("cognitive_level", sa.String(24), nullable=False, server_default="understand"),
            sa.Column("origin", sa.String(20), nullable=False, server_default="pyq"),
            sa.Column("solution_notes", sa.Text(), nullable=True),
            sa.Column("is_flagged_revision", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("is_embedded", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("embedding_model", sa.String(200), nullable=True),
            sa.Column("missed_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_pyq_questions_paper_id", "pyq_questions", ["paper_id"])
        op.create_index("ix_pyq_questions_subject_id", "pyq_questions", ["subject_id"])
        op.create_index("ix_pyq_questions_unit_id", "pyq_questions", ["unit_id"])
        op.create_index("ix_pyq_questions_topic_id", "pyq_questions", ["topic_id"])
        op.create_index("ix_pyq_questions_cluster_id", "pyq_questions", ["cluster_id"])
        op.create_index("ix_pyq_questions_question_type", "pyq_questions", ["question_type"])
        op.create_index("ix_pyq_questions_is_flagged_revision", "pyq_questions", ["is_flagged_revision"])

    if "pyq_attempts" not in tables:
        op.create_table(
            "pyq_attempts",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("question_id", sa.String(36), sa.ForeignKey("pyq_questions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("user_answer", sa.Text(), nullable=True),
            sa.Column("self_rating", sa.String(16), nullable=False, server_default="partial"),
            sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_pyq_attempts_question_id", "pyq_attempts", ["question_id"])
        op.create_index("ix_pyq_attempts_attempted_at", "pyq_attempts", ["attempted_at"])

    # Enable PYQ Intelligence by default for installs upgrading from Phase 0–2,
    # where the unimplemented stub row was seeded as disabled (0).
    if "module_states" in tables:
        bind.execute(
            sa.text("UPDATE module_states SET enabled = 1 WHERE module_id = 'pyq_intelligence'")
        )


def downgrade() -> None:
    bind = op.get_bind()
    tables = _existing_tables(bind)
    for t in ("pyq_attempts", "pyq_questions", "pyq_clusters", "pyq_papers"):
        if t in tables:
            op.drop_table(t)
