"""Add refs_json column to messages for tagged/uploaded resource badges and OS action cards.

Revision ID: 0007_message_refs
Revises: 0006_memory_and_skills
Create Date: 2026-12-26
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0007_message_refs"
down_revision: Union[str, None] = "0006_memory_and_skills"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_cols(bind: sa.engine.Connection, table: str) -> set[str]:
    rows = bind.execute(sa.text(f"PRAGMA table_info({table})")).fetchall()
    return {r[1] for r in rows}


def upgrade() -> None:
    bind = op.get_bind()
    cols = _existing_cols(bind, "messages")
    if "refs_json" not in cols:
        with op.batch_alter_table("messages", schema=None) as batch_op:
            batch_op.add_column(sa.Column("refs_json", sa.Text(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    cols = _existing_cols(bind, "messages")
    if "refs_json" in cols:
        with op.batch_alter_table("messages", schema=None) as batch_op:
            batch_op.drop_column("refs_json")
