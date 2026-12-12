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
    
    # The unique index on (candidate_id, question_bank_question_id, session_id)
    # was already added in the previous migration (48b9efa9462e).
    # If a constraint exists (from earlier constraint-based migration), drop it.
    conn = op.get_bind()
    # Check if constraint exists before dropping
    result = conn.execute(sa.text("""
        SELECT 1 FROM pg_constraint 
        WHERE conname = 'uq_candidate_question_history_candidate_question_session'
        AND conrelid = 'candidate_question_history'::regclass
    """))
    if result.scalar():
        conn.execute(sa.text('ALTER TABLE candidate_question_history DROP CONSTRAINT uq_candidate_question_history_candidate_question_session'))
    
    # Ensure the unique index exists (it should from the previous migration)
    # Check if index exists before creating
    result = conn.execute(sa.text("""
        SELECT 1 FROM pg_indexes 
        WHERE indexname = 'uq_candidate_question_history_candidate_question_session'
        AND tablename = 'candidate_question_history'
    """))
    if not result.scalar():
        op.create_index(
            'uq_candidate_question_history_candidate_question_session',
            'candidate_question_history',
            ['candidate_id', 'question_bank_question_id', 'session_id'],
            unique=True
        )


def downgrade() -> None:
    """Downgrade schema."""
    # Drop unique constraint if it exists
    conn = op.get_bind()
    result = conn.execute(sa.text("""
        SELECT 1 FROM pg_constraint 
        WHERE conname = 'uq_candidate_question_history_candidate_question_session'
        AND conrelid = 'candidate_question_history'::regclass
    """))
    if result.scalar():
        conn.execute(sa.text('ALTER TABLE candidate_question_history DROP CONSTRAINT uq_candidate_question_history_candidate_question_session'))
    
    # Drop the unique index if it exists
    result = conn.execute(sa.text("""
        SELECT 1 FROM pg_indexes 
        WHERE indexname = 'uq_candidate_question_history_candidate_question_session'
        AND tablename = 'candidate_question_history'
    """))
    if result.scalar():
        op.drop_index('uq_candidate_question_history_candidate_question_session', table_name='candidate_question_history')
    
    # Recreate the old unique index
    op.create_index(
        'idx_cqh_candidate_question',
        'candidate_question_history',
        ['candidate_id', 'question_bank_question_id'],
        unique=True
    )
