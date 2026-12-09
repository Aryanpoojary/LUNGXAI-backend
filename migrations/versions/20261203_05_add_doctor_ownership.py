"""Add Doctor ownership to patient records.

Revision ID: 20261203_05
Revises: 20261203_04
Create Date: 2026-12-03
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261203_05"
down_revision: Union[str, None] = "20261203_04"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("UPDATE users SET role = 'Doctor' WHERE role = 'user'")
    op.alter_column(
        "users",
        "role",
        existing_type=sa.String(length=50),
        server_default="Doctor",
        existing_nullable=False,
    )
    op.create_check_constraint(
        op.f("ck_users_role_valid"),
        "users",
        "role IN ('Admin', 'Doctor')",
    )

    op.add_column(
        "patients",
        sa.Column("doctor_id", sa.Uuid(as_uuid=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("patients", "doctor_id")
    op.drop_constraint(op.f("ck_users_role_valid"), "users", type_="check")
    op.alter_column(
        "users",
        "role",
        existing_type=sa.String(length=50),
        server_default=None,
        existing_nullable=False,
    )
