"""Initial ScoreOS Phase 0 & Phase 1 schema with FTS5 index.

Revision ID: 0001_initial
Revises: None
Create Date: 2026-12-22
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app.database.base import Base
import app.models  # noqa: F401

revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)
    op.execute(
        sa.text(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS document_chunks_fts USING fts5(
                chunk_id UNINDEXED,
                document_id UNINDEXED,
                subject_id UNINDEXED,
                content,
                section_title,
                filename,
                tokenize = 'porter unicode61'
            )
            """
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE IF EXISTS document_chunks_fts"))
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
