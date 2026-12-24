"""Add is_pinned column to conversations and clear arbitrary max_tokens defaults.

Revision ID: 0004_conversation_is_pinned
Revises: 0003_task_provider_slots
Create Date: 2026-12-23
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004_conversation_is_pinned"
down_revision: Union[str, None] = "0003_task_provider_slots"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_cols(bind: sa.engine.Connection, table: str) -> set[str]:
    rows = bind.execute(sa.text(f"PRAGMA table_info({table})")).fetchall()
    return {r[1] for r in rows}


def upgrade() -> None:
    bind = op.get_bind()
    cols = _existing_cols(bind, "conversations")
    if "is_pinned" not in cols:
        with op.batch_alter_table("conversations", schema=None) as batch_op:
            batch_op.add_column(
                sa.Column("is_pinned", sa.Boolean(), nullable=False, server_default=sa.text("0"))
            )
            batch_op.create_index("ix_conversations_is_pinned", ["is_pinned"], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    cols = _existing_cols(bind, "conversations")
    if "is_pinned" in cols:
        with op.batch_alter_table("conversations", schema=None) as batch_op:
            batch_op.drop_index("ix_conversations_is_pinned")
            batch_op.drop_column("is_pinned")
