"""Add interview difficulty progression fields

Revision ID: d2e178ae4d3c
Revises: d0ae2ce4e9da
Create Date: 2026-12-05 00:01:21.766214

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'd2e178ae4d3c'
down_revision: Union[str, Sequence[str], None] = 'd0ae2ce4e9da'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table_name: str, column_name: str) -> bool:
    """Check if a column exists in a table."""
    conn = op.get_bind()
    inspector = inspect(conn)
    columns = [col['name'] for col in inspector.get_columns(table_name)]
    return column_name in columns


def upgrade() -> None:
    """Upgrade schema."""
    if not _has_column('interview_sessions', 'next_difficulty'):
        op.add_column('interview_sessions', sa.Column('next_difficulty', sa.Integer(), nullable=True))
    if not _has_column('interview_sessions', 'difficulty_progression_reason'):
        op.add_column('interview_sessions', sa.Column('difficulty_progression_reason', sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    if _has_column('interview_sessions', 'difficulty_progression_reason'):
        op.drop_column('interview_sessions', 'difficulty_progression_reason')
    if _has_column('interview_sessions', 'next_difficulty'):
        op.drop_column('interview_sessions', 'next_difficulty')
