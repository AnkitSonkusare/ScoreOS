"""Add unit_id scope column to conversations.

Revision ID: 0002_add_conversation_unit_id
Revises: 0001_initial
Create Date: 2026-12-23
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_add_conversation_unit_id"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _column_exists(bind: sa.engine.Connection, table: str, column: str) -> bool:
    rows = bind.execute(sa.text(f"PRAGMA table_info({table})")).fetchall()
    return any(r[1] == column for r in rows)


def upgrade() -> None:
    bind = op.get_bind()
    if not _column_exists(bind, "conversations", "unit_id"):
        with op.batch_alter_table("conversations", schema=None) as batch_op:
            batch_op.add_column(sa.Column("unit_id", sa.String(length=36), nullable=True))
            batch_op.create_foreign_key(
                "fk_conversations_unit_id_syllabus_units",
                "syllabus_units",
                ["unit_id"],
                ["id"],
                ondelete="SET NULL",
            )
            batch_op.create_index("ix_conversations_unit_id", ["unit_id"], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    if _column_exists(bind, "conversations", "unit_id"):
        with op.batch_alter_table("conversations", schema=None) as batch_op:
            batch_op.drop_index("ix_conversations_unit_id")
            batch_op.drop_constraint("fk_conversations_unit_id_syllabus_units", type_="foreignkey")
            batch_op.drop_column("unit_id")
