"""Create doctor audit logs.

Revision ID: 20261205_11
Revises: 20261204_10
Create Date: 2026-12-05
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261205_11"
down_revision: Union[str, None] = "20261204_10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("doctor_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("resource", sa.String(length=64), nullable=False),
        sa.Column("resource_id", sa.String(length=64), nullable=True),
        sa.Column("ip_address", sa.String(length=45), nullable=True),
        sa.Column("user_agent", sa.String(length=512), nullable=True),
        sa.Column(
            "timestamp",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["doctor_id"],
            ["users.id"],
            name=op.f("fk_audit_logs_doctor_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_logs")),
    )
    op.create_index(
        "ix_audit_logs_doctor_timestamp",
        "audit_logs",
        ["doctor_id", "timestamp"],
        unique=False,
    )
    op.create_index(
        "ix_audit_logs_doctor_action_timestamp",
        "audit_logs",
        ["doctor_id", "action", "timestamp"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_audit_logs_doctor_action_timestamp",
        table_name="audit_logs",
    )
    op.drop_index("ix_audit_logs_doctor_timestamp", table_name="audit_logs")
    op.drop_table("audit_logs")
