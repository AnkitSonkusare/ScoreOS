"""Add rolling chat memory summary and active study skill columns to conversations.

Revision ID: 0006_memory_and_skills
Revises: 0005_process_timings
Create Date: 2026-12-26
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0006_memory_and_skills"
down_revision: Union[str, None] = "0005_process_timings"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_cols(bind: sa.engine.Connection, table: str) -> set[str]:
    rows = bind.execute(sa.text(f"PRAGMA table_info({table})")).fetchall()
    return {r[1] for r in rows}


def upgrade() -> None:
    bind = op.get_bind()
    cols = _existing_cols(bind, "conversations")
    with op.batch_alter_table("conversations", schema=None) as batch_op:
        if "summary_text" not in cols:
            batch_op.add_column(sa.Column("summary_text", sa.Text(), nullable=True))
        if "summary_msg_count" not in cols:
            batch_op.add_column(
                sa.Column("summary_msg_count", sa.Integer(), nullable=False, server_default="0")
            )
        if "active_skill_id" not in cols:
            batch_op.add_column(sa.Column("active_skill_id", sa.String(length=64), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    cols = _existing_cols(bind, "conversations")
    with op.batch_alter_table("conversations", schema=None) as batch_op:
        for col in ("active_skill_id", "summary_msg_count", "summary_text"):
            if col in cols:
                batch_op.drop_column(col)
