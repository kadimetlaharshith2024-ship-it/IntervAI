"""add_overall_ewma_score_column

Revision ID: c36c2aeb2def
Revises: 08c804dea6ea
Create Date: 2026-12-16

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'c36c2aeb2def'
down_revision: Union[str, Sequence[str], None] = '08c804dea6ea'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(table_name: str) -> bool:
    """Check if a table exists."""
    conn = op.get_bind()
    inspector = inspect(conn)
    return table_name in inspector.get_table_names()


def _has_column(table_name: str, column_name: str) -> bool:
    """Check if a column exists in a table."""
    conn = op.get_bind()
    inspector = inspect(conn)
    columns = [col['name'] for col in inspector.get_columns(table_name)]
    return column_name in columns


def upgrade() -> None:
    """Upgrade schema."""
    if _has_table('user_skill_levels') and not _has_column('user_skill_levels', 'overall_ewma_score'):
        op.add_column('user_skill_levels', sa.Column('overall_ewma_score', sa.Float(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    if _has_table('user_skill_levels') and _has_column('user_skill_levels', 'overall_ewma_score'):
        op.drop_column('user_skill_levels', 'overall_ewma_score')