"""Add image_model, ocr_model, is_default_image, is_default_ocr to ai_providers.

Revision ID: 0003_task_provider_slots
Revises: 0002_add_conversation_unit_id
Create Date: 2026-12-23
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_task_provider_slots"
down_revision: Union[str, None] = "0002_add_conversation_unit_id"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_cols(bind: sa.engine.Connection, table: str) -> set[str]:
    rows = bind.execute(sa.text(f"PRAGMA table_info({table})")).fetchall()
    return {r[1] for r in rows}


def upgrade() -> None:
    bind = op.get_bind()
    cols = _existing_cols(bind, "ai_providers")
    with op.batch_alter_table("ai_providers", schema=None) as batch_op:
        if "image_model" not in cols:
            batch_op.add_column(sa.Column("image_model", sa.String(length=200), nullable=True))
        if "ocr_model" not in cols:
            batch_op.add_column(sa.Column("ocr_model", sa.String(length=200), nullable=True))
        if "is_default_image" not in cols:
            batch_op.add_column(
                sa.Column("is_default_image", sa.Boolean(), nullable=False, server_default=sa.text("0"))
            )
        if "is_default_ocr" not in cols:
            batch_op.add_column(
                sa.Column("is_default_ocr", sa.Boolean(), nullable=False, server_default=sa.text("0"))
            )


def downgrade() -> None:
    bind = op.get_bind()
    cols = _existing_cols(bind, "ai_providers")
    with op.batch_alter_table("ai_providers", schema=None) as batch_op:
        for col in ("is_default_ocr", "is_default_image", "ocr_model", "image_model"):
            if col in cols:
                batch_op.drop_column(col)
