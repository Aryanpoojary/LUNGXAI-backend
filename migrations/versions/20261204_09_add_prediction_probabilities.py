"""Store per-class probabilities on predictions.

Revision ID: 20261204_09
Revises: 20261204_08
Create Date: 2026-12-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20261204_09"
down_revision: Union[str, None] = "20261204_08"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "predictions",
        sa.Column("probabilities", postgresql.JSONB(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("predictions", "probabilities")
