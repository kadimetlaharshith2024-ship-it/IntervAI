"""fix_candidate_question_history_unique_constraint

Revision ID: 122c17314e83
Revises: 48b9efa9462e
Create Date: 2026-12-12 14:33:01.284934

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '122c17314e83'
down_revision: Union[str, Sequence[str], None] = '48b9efa9462e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Drop the old unique index on (candidate_id, question_bank_question_id)
    # This index was preventing the same question from being shown to the same 
    # candidate in different sessions, or to different candidates in the same session.
    op.drop_index('idx_cqh_candidate_question', table_name='candidate_question_history')
    
    # The new unique constraint on (candidate_id, question_bank_question_id, session_id)
    # was already added in the previous migration (48b9efa9462e) as a unique index
    # This allows the same question to be shown to:
    # - Different candidates in the same session
    # - The same candidate in different sessions
    # But prevents duplicate recording for the exact same (candidate, question, session) combo


def downgrade() -> None:
    """Downgrade schema."""
    # Recreate the old unique index
    op.create_index(
        'idx_cqh_candidate_question',
        'candidate_question_history',
        ['candidate_id', 'question_bank_question_id'],
        unique=True
    )
    
    # Drop the new unique index
    op.drop_index('uq_candidate_question_history_candidate_question_session', table_name='candidate_question_history')
