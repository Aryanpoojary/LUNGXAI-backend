"""Create stored prediction reports.

Revision ID: 20261203_04
Revises: 20261203_03
Create Date: 2026-12-03
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261203_04"
down_revision: Union[str, None] = "20261203_03"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "prediction_reports",
        sa.Column("report_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("prediction_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column(
            "content_type",
            sa.String(length=100),
            nullable=False,
        ),
        sa.Column("file_size_bytes", sa.Integer(), nullable=False),
        sa.Column("pdf_data", sa.LargeBinary(), nullable=False),
        sa.Column(
            "generated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "file_size_bytes > 0",
            name=op.f("ck_prediction_reports_file_size_positive"),
        ),
        sa.ForeignKeyConstraint(
            ["prediction_id"],
            ["predictions.prediction_id"],
            name=op.f("fk_prediction_reports_prediction_id_predictions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("report_id", name=op.f("pk_prediction_reports")),
    )
    op.create_index(
        op.f("ix_prediction_reports_prediction_id"),
        "prediction_reports",
        ["prediction_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_prediction_reports_prediction_id"),
        table_name="prediction_reports",
    )
    op.drop_table("prediction_reports")
