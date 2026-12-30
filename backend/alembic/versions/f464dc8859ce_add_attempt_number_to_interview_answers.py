"""add_attempt_number_to_interview_answers

Revision ID: f464dc8859ce
Revises: d9a421b5c345
Create Date: 2026-10-11 12:52:04.615864

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'f464dc8859ce'
down_revision: Union[str, Sequence[str], None] = 'd9a421b5c345'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table_name: str, column_name: str) -> bool:
    """Check if a column exists in a table."""
    conn = op.get_bind()
    inspector = inspect(conn)
    columns = [col['name'] for col in inspector.get_columns(table_name)]
    return column_name in columns


def _has_index(table_name: str, index_name: str) -> bool:
    """Check if an index exists on a table."""
    conn = op.get_bind()
    inspector = inspect(conn)
    indexes = [idx['name'] for idx in inspector.get_indexes(table_name)]
    return index_name in indexes


def upgrade() -> None:
    """Upgrade schema: Add attempt_number column and performance indexes."""
    if not _has_column('interview_answers', 'attempt_number'):
        op.add_column(
            'interview_answers',
            sa.Column('attempt_number', sa.Integer(), nullable=False, server_default='1')
        )
    if not _has_index('interview_answers', 'idx_answers_question_attempt'):
        op.create_index(
            'idx_answers_question_attempt',
            'interview_answers',
            ['question_id', 'attempt_number']
        )
    if not _has_index('interview_answers', 'idx_answers_session_question_attempt'):
        op.create_index(
            'idx_answers_session_question_attempt',
            'interview_answers',
            ['session_id', 'question_id', 'attempt_number']
        )


def downgrade() -> None:
    """Downgrade schema: Drop performance indexes and attempt_number column."""
    if _has_index('interview_answers', 'idx_answers_session_question_attempt'):
        op.drop_index('idx_answers_session_question_attempt', table_name='interview_answers')
    if _has_index('interview_answers', 'idx_answers_question_attempt'):
        op.drop_index('idx_answers_question_attempt', table_name='interview_answers')
    if _has_column('interview_answers', 'attempt_number'):
        op.drop_column('interview_answers', 'attempt_number')
