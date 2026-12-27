"""Drop unused quiz_checks table after removing Check me feature.

Revision ID: 0009_drop_quiz_checks
Revises: 0008_adaptive_agent_and_stats
Create Date: 2026-12-27
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0009_drop_quiz_checks"
down_revision: Union[str, None] = "0008_adaptive_agent_and_stats"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_tables(bind: sa.engine.Connection) -> set[str]:
    rows = bind.execute(sa.text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()
    return {r[0] for r in rows}


def upgrade() -> None:
    bind = op.get_bind()
    if "quiz_checks" in _existing_tables(bind):
        op.drop_table("quiz_checks")


def downgrade() -> None:
    bind = op.get_bind()
    if "quiz_checks" not in _existing_tables(bind):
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
