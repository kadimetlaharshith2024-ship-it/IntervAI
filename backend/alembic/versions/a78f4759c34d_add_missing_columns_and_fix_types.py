"""add_missing_columns_and_fix_types

Revision ID: a78f4759c34d
Revises: 8f3b2c1d9e8f
Create Date: 2026-12-16 00:46:56.564243

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'a78f4759c34d'
down_revision: Union[str, Sequence[str], None] = '8f3b2c1d9e8f'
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


def _get_column_type(table_name: str, column_name: str):
    """Get the type of a column."""
    conn = op.get_bind()
    inspector = inspect(conn)
    columns = inspector.get_columns(table_name)
    for col in columns:
        if col['name'] == column_name:
            return col['type']
    return None


def upgrade() -> None:
    """Upgrade schema."""
    # Change identified_gaps from ARRAY(TEXT) to JSON with proper conversion
    if _has_table('interview_answers') and _has_column('interview_answers', 'identified_gaps'):
        col_type = _get_column_type('interview_answers', 'identified_gaps')
        if col_type and 'ARRAY' in str(col_type).upper():
            # Convert text[] to json using array_to_json
            op.execute("ALTER TABLE interview_answers ALTER COLUMN identified_gaps TYPE JSON USING array_to_json(identified_gaps)")
    
    # Add candidate_id column to question_usage_history
    if _has_table('question_usage_history') and not _has_column('question_usage_history', 'candidate_id'):
        op.add_column('question_usage_history', sa.Column('candidate_id', sa.UUID(), nullable=True))
        op.create_index(op.f('ix_question_usage_history_candidate_id'), 'question_usage_history', ['candidate_id'], unique=False)
        
        # Drop old unique index and create new one with candidate_id
        conn = op.get_bind()
        inspector = inspect(conn)
        indexes = inspector.get_indexes('question_usage_history')
        for idx in indexes:
            if idx['name'] == 'uq_question_usage_history_question_session_type':
                op.drop_index('uq_question_usage_history_question_session_type', table_name='question_usage_history')
                break
        
        op.create_index('uq_question_usage_history_question_session_type_candidate', 'question_usage_history', ['question_id', 'session_id', 'session_type', 'candidate_id'], unique=True)
        op.create_foreign_key('fk_question_usage_history_candidate_id_users', 'question_usage_history', 'users', ['candidate_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    """Downgrade schema."""
    # Revert identified_gaps from JSON to ARRAY(TEXT)
    if _has_table('interview_answers') and _has_column('interview_answers', 'identified_gaps'):
        col_type = _get_column_type('interview_answers', 'identified_gaps')
        if col_type and 'JSON' in str(col_type).upper():
            op.execute("ALTER TABLE interview_answers ALTER COLUMN identified_gaps TYPE TEXT[] USING (CASE WHEN identified_gaps = '[]'::json THEN '{}'::text[] ELSE (SELECT array_agg(elem) FROM json_array_elements_text(identified_gaps) AS elem) END)")
    
    # Remove candidate_id column from question_usage_history
    if _has_table('question_usage_history') and _has_column('question_usage_history', 'candidate_id'):
        # Drop foreign key
        op.drop_constraint('fk_question_usage_history_candidate_id_users', 'question_usage_history', type_='foreignkey')
        
        # Drop new unique index
        op.drop_index('uq_question_usage_history_question_session_type_candidate', table_name='question_usage_history')
        
        # Drop candidate_id index
        op.drop_index(op.f('ix_question_usage_history_candidate_id'), table_name='question_usage_history')
        
        # Recreate old unique index
        op.create_index('uq_question_usage_history_question_session_type', 'question_usage_history', ['question_id', 'session_id', 'session_type'], unique=True)
        
        # Drop column
        op.drop_column('question_usage_history', 'candidate_id')
