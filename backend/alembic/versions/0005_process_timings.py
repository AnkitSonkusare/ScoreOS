"""Add real timing columns for documents, pages, processing jobs, and chat messages.

Revision ID: 0005_process_timings
Revises: 0004_conversation_is_pinned
Create Date: 2026-12-23
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0005_process_timings"
down_revision: Union[str, None] = "0004_conversation_is_pinned"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_cols(bind: sa.engine.Connection, table: str) -> set[str]:
    rows = bind.execute(sa.text(f"PRAGMA table_info({table})")).fetchall()
    return {r[1] for r in rows}


def upgrade() -> None:
    bind = op.get_bind()

    for table, col in (
        ("documents", "processing_ms"),
        ("document_pages", "duration_ms"),
        ("processing_jobs", "duration_ms"),
        ("messages", "duration_ms"),
    ):
        if col not in _existing_cols(bind, table):
            with op.batch_alter_table(table, schema=None) as batch_op:
                batch_op.add_column(sa.Column(col, sa.Integer(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()

    for table, col in (
        ("messages", "duration_ms"),
        ("processing_jobs", "duration_ms"),
        ("document_pages", "duration_ms"),
        ("documents", "processing_ms"),
    ):
        if col in _existing_cols(bind, table):
            with op.batch_alter_table(table, schema=None) as batch_op:
                batch_op.drop_column(col)
