"""Add source and inference metadata to predictions.

Revision ID: 20261205_12
Revises: 20261205_11
Create Date: 2026-12-05
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261205_12"
down_revision: Union[str, None] = "20261205_11"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "predictions",
        sa.Column(
            "source",
            sa.String(length=16),
            server_default=sa.text("'Manual'"),
            nullable=False,
        ),
    )
    op.add_column(
        "predictions",
        sa.Column("ai_model_version", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "predictions",
        sa.Column("inference_time_ms", sa.Float(), nullable=True),
    )
    op.add_column(
        "predictions",
        sa.Column(
            "gradcam_available",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )
    op.execute(
        "UPDATE predictions "
        "SET gradcam_available = "
        "(gradcam_path IS NOT NULL AND gradcam_path <> '')"
    )
    op.create_check_constraint(
        op.f("ck_predictions_valid_source"),
        "predictions",
        "source IN ('AI', 'Manual', 'Imported')",
    )
    op.create_check_constraint(
        op.f("ck_predictions_nonnegative_inference_time_ms"),
        "predictions",
        "inference_time_ms IS NULL OR inference_time_ms >= 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_predictions_nonnegative_inference_time_ms"),
        "predictions",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_predictions_valid_source"),
        "predictions",
        type_="check",
    )
    op.drop_column("predictions", "gradcam_available")
    op.drop_column("predictions", "inference_time_ms")
    op.drop_column("predictions", "ai_model_version")
    op.drop_column("predictions", "source")
