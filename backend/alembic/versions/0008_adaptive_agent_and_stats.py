"""Add Adaptive AI Learning Agent tables, profile fields, chat overrides, and usage telemetry.

Revision ID: 0008_adaptive_agent_and_stats
Revises: 0007_message_refs
Create Date: 2026-12-27
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0008_adaptive_agent_and_stats"
down_revision: Union[str, None] = "0007_message_refs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_cols(bind: sa.engine.Connection, table: str) -> set[str]:
    rows = bind.execute(sa.text(f"PRAGMA table_info({table})")).fetchall()
    return {r[1] for r in rows}


def _existing_tables(bind: sa.engine.Connection) -> set[str]:
    rows = bind.execute(sa.text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()
    return {r[0] for r in rows}


def upgrade() -> None:
    bind = op.get_bind()
    tables = _existing_tables(bind)

    lp_cols = _existing_cols(bind, "learner_profile")
    with op.batch_alter_table("learner_profile", schema=None) as batch_op:
        if "english_proficiency" not in lp_cols:
            batch_op.add_column(sa.Column("english_proficiency", sa.String(24), nullable=False, server_default="comfortable"))
        if "existing_knowledge_level" not in lp_cols:
            batch_op.add_column(sa.Column("existing_knowledge_level", sa.String(24), nullable=False, server_default="mixed"))
        if "default_teaching_mode" not in lp_cols:
            batch_op.add_column(sa.Column("default_teaching_mode", sa.String(24), nullable=False, server_default="auto"))
        if "academic_goals" not in lp_cols:
            batch_op.add_column(sa.Column("academic_goals", sa.Text(), nullable=True))
        if "subject_interests" not in lp_cols:
            batch_op.add_column(sa.Column("subject_interests", sa.Text(), nullable=True))
        if "global_target_marks" not in lp_cols:
            batch_op.add_column(sa.Column("global_target_marks", sa.Float(), nullable=True))
        if "adaptive_enabled" not in lp_cols:
            batch_op.add_column(sa.Column("adaptive_enabled", sa.Boolean(), nullable=False, server_default=sa.true()))
        if "auto_exam_urgency" not in lp_cols:
            batch_op.add_column(sa.Column("auto_exam_urgency", sa.Boolean(), nullable=False, server_default=sa.true()))
        if "llm_gap_extractor_enabled" not in lp_cols:
            batch_op.add_column(sa.Column("llm_gap_extractor_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))

    conv_cols = _existing_cols(bind, "conversations")
    with op.batch_alter_table("conversations", schema=None) as batch_op:
        if "teaching_mode" not in conv_cols:
            batch_op.add_column(sa.Column("teaching_mode", sa.String(24), nullable=False, server_default="auto"))
        if "session_language" not in conv_cols:
            batch_op.add_column(sa.Column("session_language", sa.String(60), nullable=True))

    if "subject_learning_profiles" not in tables:
        op.create_table(
            "subject_learning_profiles",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("subject_id", sa.String(36), sa.ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("preferred_language", sa.String(60), nullable=True),
            sa.Column("explanation_complexity", sa.String(32), nullable=True),
            sa.Column("learning_pace", sa.String(24), nullable=True),
            sa.Column("teaching_style", sa.String(32), nullable=True),
            sa.Column("exam_orientation", sa.String(32), nullable=True),
            sa.Column("default_teaching_mode", sa.String(24), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("subject_id", name="uq_subject_learning_profile_subject"),
        )
        op.create_index("ix_subject_learning_profiles_subject_id", "subject_learning_profiles", ["subject_id"])

    if "knowledge_gaps" not in tables:
        op.create_table(
            "knowledge_gaps",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("subject_id", sa.String(36), sa.ForeignKey("subjects.id", ondelete="CASCADE"), nullable=True),
            sa.Column("unit_id", sa.String(36), sa.ForeignKey("syllabus_units.id", ondelete="SET NULL"), nullable=True),
            sa.Column("topic_id", sa.String(36), sa.ForeignKey("syllabus_topics.id", ondelete="SET NULL"), nullable=True),
            sa.Column("gap_type", sa.String(24), nullable=False, server_default="understanding"),
            sa.Column("concept", sa.String(240), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("source", sa.String(32), nullable=False, server_default="chat_confusion"),
            sa.Column("severity", sa.String(16), nullable=False, server_default="medium"),
            sa.Column("status", sa.String(20), nullable=False, server_default="open"),
            sa.Column("hit_count", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_knowledge_gaps_subject_id", "knowledge_gaps", ["subject_id"])
        op.create_index("ix_knowledge_gaps_topic_id", "knowledge_gaps", ["topic_id"])
        op.create_index("ix_knowledge_gaps_gap_type", "knowledge_gaps", ["gap_type"])
        op.create_index("ix_knowledge_gaps_status", "knowledge_gaps", ["status"])
        op.create_index("ix_knowledge_gaps_last_seen_at", "knowledge_gaps", ["last_seen_at"])

    if "learning_signals" not in tables:
        op.create_table(
            "learning_signals",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("subject_id", sa.String(36), sa.ForeignKey("subjects.id", ondelete="SET NULL"), nullable=True),
            sa.Column("topic_id", sa.String(36), sa.ForeignKey("syllabus_topics.id", ondelete="SET NULL"), nullable=True),
            sa.Column("conversation_id", sa.String(36), sa.ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True),
            sa.Column("message_id", sa.String(36), nullable=True),
            sa.Column("signal_type", sa.String(40), nullable=False),
            sa.Column("value_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_learning_signals_subject_id", "learning_signals", ["subject_id"])
        op.create_index("ix_learning_signals_conversation_id", "learning_signals", ["conversation_id"])
        op.create_index("ix_learning_signals_message_id", "learning_signals", ["message_id"])
        op.create_index("ix_learning_signals_signal_type", "learning_signals", ["signal_type"])
        op.create_index("ix_learning_signals_created_at", "learning_signals", ["created_at"])

    if "adaptation_suggestions" not in tables:
        op.create_table(
            "adaptation_suggestions",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("subject_id", sa.String(36), sa.ForeignKey("subjects.id", ondelete="CASCADE"), nullable=True),
            sa.Column("target_field", sa.String(48), nullable=False),
            sa.Column("suggested_value", sa.String(80), nullable=False),
            sa.Column("reason", sa.Text(), nullable=False),
            sa.Column("evidence_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_adaptation_suggestions_subject_id", "adaptation_suggestions", ["subject_id"])
        op.create_index("ix_adaptation_suggestions_status", "adaptation_suggestions", ["status"])

    if "usage_events" not in tables:
        op.create_table(
            "usage_events",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("purpose", sa.String(40), nullable=False),
            sa.Column("provider_name", sa.String(120), nullable=True),
            sa.Column("model", sa.String(200), nullable=True),
            sa.Column("is_local", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("subject_id", sa.String(36), sa.ForeignKey("subjects.id", ondelete="SET NULL"), nullable=True),
            sa.Column("conversation_id", sa.String(36), sa.ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True),
            sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("tokens_estimated", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_usage_events_purpose", "usage_events", ["purpose"])
        op.create_index("ix_usage_events_model", "usage_events", ["model"])
        op.create_index("ix_usage_events_subject_id", "usage_events", ["subject_id"])
        op.create_index("ix_usage_events_conversation_id", "usage_events", ["conversation_id"])
        op.create_index("ix_usage_events_created_at", "usage_events", ["created_at"])

    if "quiz_checks" not in tables:
        op.create_table(
            "quiz_checks",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("conversation_id", sa.String(36), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("message_id", sa.String(36), nullable=False),
            sa.Column("subject_id", sa.String(36), sa.ForeignKey("subjects.id", ondelete="SET NULL"), nullable=True),
            sa.Column("topic_id", sa.String(36), sa.ForeignKey("syllabus_topics.id", ondelete="SET NULL"), nullable=True),
            sa.Column("concept", sa.String(240), nullable=False),
            sa.Column("questions_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("user_answers_json", sa.Text(), nullable=True),
            sa.Column("evaluation_json", sa.Text(), nullable=True),
            sa.Column("score_pct", sa.Float(), nullable=True),
            sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_quiz_checks_conversation_id", "quiz_checks", ["conversation_id"])
        op.create_index("ix_quiz_checks_message_id", "quiz_checks", ["message_id"])


def downgrade() -> None:
    bind = op.get_bind()
    tables = _existing_tables(bind)
    for t in (
        "quiz_checks",
        "usage_events",
        "adaptation_suggestions",
        "learning_signals",
        "knowledge_gaps",
        "subject_learning_profiles",
    ):
        if t in tables:
            op.drop_table(t)

    conv_cols = _existing_cols(bind, "conversations")
    with op.batch_alter_table("conversations", schema=None) as batch_op:
        if "session_language" in conv_cols:
            batch_op.drop_column("session_language")
        if "teaching_mode" in conv_cols:
            batch_op.drop_column("teaching_mode")

    lp_cols = _existing_cols(bind, "learner_profile")
    with op.batch_alter_table("learner_profile", schema=None) as batch_op:
        for col in (
            "llm_gap_extractor_enabled",
            "auto_exam_urgency",
            "adaptive_enabled",
            "global_target_marks",
            "subject_interests",
            "academic_goals",
            "default_teaching_mode",
            "existing_knowledge_level",
            "english_proficiency",
        ):
            if col in lp_cols:
                batch_op.drop_column(col)
