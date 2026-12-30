"""add_reg_number_to_users

Adds reg_number column to users for student registration numbers (e.g. 24BCE1234 / 24BCE12345).

Revision ID: d4e5f6a7b9c0
Revises: c3d4e5f6a7b8
Create Date: 2026-12-30
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision: str = "d4e5f6a7b9c0"
down_revision: Union[str, Sequence[str], None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table_name: str, column_name: str) -> bool:
    conn = op.get_bind()
    cols = [col["name"] for col in inspect(conn).get_columns(table_name)]
    return column_name in cols


def upgrade() -> None:
    if not _has_column("users", "reg_number"):
        op.add_column("users", sa.Column("reg_number", sa.String(length=20), nullable=True))
        op.create_index("ix_users_reg_number", "users", ["reg_number"], unique=False)


def downgrade() -> None:
    if _has_column("users", "reg_number"):
        op.drop_index("ix_users_reg_number", table_name="users")
        op.drop_column("users", "reg_number")
