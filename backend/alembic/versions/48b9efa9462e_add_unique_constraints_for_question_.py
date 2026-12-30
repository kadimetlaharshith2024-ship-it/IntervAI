"""add_unique_constraints_for_question_usage_idempotency

Revision ID: 48b9efa9462e
Revises: 9fce185e2d47
Create Date: 2026-12-12 14:02:57.957933

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = '48b9efa9462e'
down_revision: Union[str, Sequence[str], None] = '9fce185e2d47'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_index(table_name: str, index_name: str) -> bool:
    """Check if an index exists on a table."""
    conn = op.get_bind()
    inspector = inspect(conn)
    indexes = [idx['name'] for idx in inspector.get_indexes(table_name)]
    return index_name in indexes


def upgrade() -> None:
    """Upgrade schema."""
    # Add unique index on candidate_question_history for (candidate_id, question_bank_question_id, session_id)
    # This ensures a question is only recorded once per candidate per session
    if not _has_index('candidate_question_history', 'uq_candidate_question_history_candidate_question_session'):
        op.create_index(
            'uq_candidate_question_history_candidate_question_session',
            'candidate_question_history',
            ['candidate_id', 'question_bank_question_id', 'session_id'],
            unique=True
        )
    
    # Add unique index on question_usage_history for (question_id, session_id, session_type)
    # This ensures a question usage is only recorded once per question per session per type
    if not _has_index('question_usage_history', 'uq_question_usage_history_question_session_type'):
        op.create_index(
            'uq_question_usage_history_question_session_type',
            'question_usage_history',
            ['question_id', 'session_id', 'session_type'],
            unique=True
        )


def downgrade() -> None:
    """Downgrade schema."""
    # Drop constraints if they exist
    conn = op.get_bind()
    
    for table, constraint in [
        ('question_usage_history', 'uq_question_usage_history_question_session_type'),
        ('candidate_question_history', 'uq_candidate_question_history_candidate_question_session'),
    ]:
        try:
            conn.execute(sa.text(f'ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {constraint}'))
        except Exception:
            pass
    
    # Drop unique indexes if they exist
    for index, table in [
        ('uq_question_usage_history_question_session_type', 'question_usage_history'),
        ('uq_candidate_question_history_candidate_question_session', 'candidate_question_history'),
    ]:
        if _has_index(table, index):
            try:
                conn.execute(sa.text(f'DROP INDEX IF EXISTS {index}'))
            except Exception:
                pass
