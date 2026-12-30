"""add_admin_role_student_profile_and_shortlistings

Adds role, academic profile fields, and last_login_at to users,
plus the shortlistings table for admin shortlisting history.

Revision ID: c3d4e5f6a7b8
Revises: a1b2c3d4e5f7
Create Date: 2026-12-30
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql


revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(table_name: str) -> bool:
    conn = op.get_bind()
    return table_name in inspect(conn).get_table_names()


def _has_column(table_name: str, column_name: str) -> bool:
    conn = op.get_bind()
    cols = [col["name"] for col in inspect(conn).get_columns(table_name)]
    return column_name in cols


def upgrade() -> None:
    if _has_table("users"):
        if not _has_column("users", "role"):
            op.add_column(
                "users",
                sa.Column("role", sa.String(length=20), nullable=False, server_default="student"),
            )
            op.create_index("ix_users_role", "users", ["role"], unique=False)
        if not _has_column("users", "cgpa"):
            op.add_column("users", sa.Column("cgpa", sa.Float(), nullable=True))
        if not _has_column("users", "tenth_percentage"):
            op.add_column("users", sa.Column("tenth_percentage", sa.Float(), nullable=True))
        if not _has_column("users", "twelfth_percentage"):
            op.add_column("users", sa.Column("twelfth_percentage", sa.Float(), nullable=True))
        if not _has_column("users", "active_backlogs"):
            op.add_column("users", sa.Column("active_backlogs", sa.Integer(), nullable=True))
        if not _has_column("users", "profile_completed"):
            op.add_column(
                "users",
                sa.Column("profile_completed", sa.Boolean(), nullable=False, server_default="false"),
            )
        if not _has_column("users", "last_login_at"):
            op.add_column(
                "users",
                sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
            )

    if not _has_table("shortlistings"):
        op.create_table(
            "shortlistings",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column(
                "created_by_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("users.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("criteria_json", sa.JSON(), nullable=False),
            sa.Column("matched_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("matched_user_ids", sa.JSON(), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
        )
        op.create_index("ix_shortlistings_created_by_id", "shortlistings", ["created_by_id"], unique=False)
        op.create_index("ix_shortlistings_created_at", "shortlistings", ["created_at"], unique=False)


def downgrade() -> None:
    if _has_table("shortlistings"):
        op.drop_index("ix_shortlistings_created_at", table_name="shortlistings")
        op.drop_index("ix_shortlistings_created_by_id", table_name="shortlistings")
        op.drop_table("shortlistings")

    if _has_table("users"):
        for col in (
            "last_login_at",
            "profile_completed",
            "active_backlogs",
            "twelfth_percentage",
            "tenth_percentage",
            "cgpa",
        ):
            if _has_column("users", col):
                op.drop_column("users", col)
        if _has_column("users", "role"):
            op.drop_index("ix_users_role", table_name="users")
            op.drop_column("users", "role")
