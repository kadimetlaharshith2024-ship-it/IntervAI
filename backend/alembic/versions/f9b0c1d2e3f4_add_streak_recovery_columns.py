"""add_streak_recovery_columns

Adds recoverable_streak and recoverable_missed_date columns to
user_learning_profiles so students can refill a broken streak with EXP.

Revision ID: f9b0c1d2e3f4
Revises: f8a9b0c1d2e3
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision: str = "f9b0c1d2e3f4"
down_revision: Union[str, Sequence[str], None] = "f8a9b0c1d2e3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table_name: str, column_name: str) -> bool:
    conn = op.get_bind()
    if table_name not in inspect(conn).get_table_names():
        return False
    cols = [c["name"] for c in inspect(conn).get_columns(table_name)]
    return column_name in cols


def upgrade() -> None:
    if not _has_column("user_learning_profiles", "recoverable_streak"):
        op.add_column(
            "user_learning_profiles",
            sa.Column("recoverable_streak", sa.Integer(), nullable=False, server_default="0"),
        )
    if not _has_column("user_learning_profiles", "recoverable_missed_date"):
        op.add_column(
            "user_learning_profiles",
            sa.Column("recoverable_missed_date", sa.Date(), nullable=True),
        )


def downgrade() -> None:
    if _has_column("user_learning_profiles", "recoverable_missed_date"):
        op.drop_column("user_learning_profiles", "recoverable_missed_date")
    if _has_column("user_learning_profiles", "recoverable_streak"):
        op.drop_column("user_learning_profiles", "recoverable_streak")
