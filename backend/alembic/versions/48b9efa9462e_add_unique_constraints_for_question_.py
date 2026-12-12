"""add_unique_constraints_for_question_usage_idempotency

Revision ID: 48b9efa9462e
Revises: 9fce185e2d47
Create Date: 2026-12-12 14:02:57.957933

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '48b9efa9462e'
down_revision: Union[str, Sequence[str], None] = '9fce185e2d47'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Add unique constraint on candidate_question_history for (candidate_id, question_bank_question_id, session_id)
    # This ensures a question is only recorded once per candidate per session
    op.create_unique_constraint(
        'uq_candidate_question_history_candidate_question_session',
        'candidate_question_history',
        ['candidate_id', 'question_bank_question_id', 'session_id']
    )
    
    # Add unique constraint on question_usage_history for (question_id, session_id, session_type)
    # This ensures a question usage is only recorded once per question per session per type
    op.create_unique_constraint(
        'uq_question_usage_history_question_session_type',
        'question_usage_history',
        ['question_id', 'session_id', 'session_type']
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('uq_question_usage_history_question_session_type', 'question_usage_history', type_='unique')
    op.drop_constraint('uq_candidate_question_history_candidate_question_session', 'candidate_question_history', type_='unique')
