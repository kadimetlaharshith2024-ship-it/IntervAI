"""add_key_points_to_question_bank_questions

Revision ID: a74a40c9bd7e
Revises: 878dbc538826
Create Date: 2026-12-15 01:43:42.641157

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'a74a40c9bd7e'
down_revision: Union[str, Sequence[str], None] = '878dbc538826'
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
    # Only add column if table exists and column doesn't exist
    if _has_table('question_bank_questions') and not _has_column('question_bank_questions', 'key_points'):
        op.add_column(
            'question_bank_questions',
            sa.Column('key_points', sa.ARRAY(sa.Text()), nullable=False, server_default='{}')
        )


def downgrade() -> None:
    """Downgrade schema."""
    if _has_table('question_bank_questions') and _has_column('question_bank_questions', 'key_points'):
        op.drop_column('question_bank_questions', 'key_points')
