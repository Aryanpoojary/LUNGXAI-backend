"""Add indexes for prediction history queries.

Revision ID: 20261204_06
Revises: 20261203_05
Create Date: 2026-12-04
"""

from typing import Sequence, Union

from alembic import op

revision: str = "20261204_06"
down_revision: Union[str, None] = "20261203_05"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        op.f("ix_predictions_created_at"),
        "predictions",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_predictions_predicted_disease"),
        "predictions",
        ["predicted_disease"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_predictions_predicted_disease"),
        table_name="predictions",
    )
    op.drop_index(
        op.f("ix_predictions_created_at"),
        table_name="predictions",
    )
