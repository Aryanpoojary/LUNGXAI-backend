"""Add persistent login throttling and password history.

Revision ID: 20261205_13
Revises: 20261205_12
Create Date: 2026-12-05
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261205_13"
down_revision: Union[str, None] = "20261205_12"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "auth_login_attempts",
        sa.Column("bucket_hash", sa.String(length=64), nullable=False),
        sa.Column("failure_count", sa.Integer(), nullable=False),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("blocked_until", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "failure_count > 0",
            name=op.f("ck_auth_login_attempts_failure_count_positive"),
        ),
        sa.PrimaryKeyConstraint(
            "bucket_hash",
            name=op.f("pk_auth_login_attempts"),
        ),
    )
    op.create_index(
        "ix_auth_login_attempts_last_attempt_at",
        "auth_login_attempts",
        ["last_attempt_at"],
        unique=False,
    )
    op.create_table(
        "password_history",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_password_history_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_password_history")),
    )
    op.create_index(
        "ix_password_history_user_created_at",
        "password_history",
        ["user_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_password_history_user_created_at",
        table_name="password_history",
    )
    op.drop_table("password_history")
    op.drop_index(
        "ix_auth_login_attempts_last_attempt_at",
        table_name="auth_login_attempts",
    )
    op.drop_table("auth_login_attempts")
