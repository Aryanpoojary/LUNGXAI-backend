"""Add composite index for per-patient prediction history.

Revision ID: 20261204_08
Revises: 20261204_07
Create Date: 2026-12-04
"""

from typing import Sequence, Union

from alembic import op

revision: str = "20261204_08"
down_revision: Union[str, None] = "20261204_07"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_predictions_patient_id_created_at",
        "predictions",
        ["patient_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_predictions_patient_id_created_at", table_name="predictions")
