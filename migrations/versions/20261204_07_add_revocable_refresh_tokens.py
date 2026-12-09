"""Add revocable refresh-token sessions and user token versions.

Revision ID: 20261204_07
Revises: 20261204_06
Create Date: 2026-12-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261204_07"
down_revision: Union[str, None] = "20261204_06"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "token_version",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f("ck_users_token_version_nonnegative"),
        "users",
        "token_version >= 0",
    )
    op.create_table(
        "refresh_token_sessions",
        sa.Column("family_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("token_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_refresh_token_sessions_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "family_id",
            name=op.f("pk_refresh_token_sessions"),
        ),
        sa.UniqueConstraint(
            "token_id",
            name=op.f("uq_refresh_token_sessions_token_id"),
        ),
    )
    op.create_index(
        op.f("ix_refresh_token_sessions_user_id"),
        "refresh_token_sessions",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_refresh_token_sessions_expires_at"),
        "refresh_token_sessions",
        ["expires_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_refresh_token_sessions_expires_at"),
        table_name="refresh_token_sessions",
    )
    op.drop_index(
        op.f("ix_refresh_token_sessions_user_id"),
        table_name="refresh_token_sessions",
    )
    op.drop_table("refresh_token_sessions")
    op.drop_constraint(
        op.f("ck_users_token_version_nonnegative"),
        "users",
        type_="check",
    )
    op.drop_column("users", "token_version")
