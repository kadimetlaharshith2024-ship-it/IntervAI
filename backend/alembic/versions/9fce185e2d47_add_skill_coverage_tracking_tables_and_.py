"""Add skill coverage tracking tables and question usage history

Revision ID: 9fce185e2d47
Revises: 988ff725a6d2
Create Date: 2026-12-07 20:41:18.533516

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '9fce185e2d47'
down_revision: Union[str, Sequence[str], None] = '988ff725a6d2'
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


def _has_index(table_name: str, index_name: str) -> bool:
    """Check if an index exists on a table."""
    conn = op.get_bind()
    inspector = inspect(conn)
    indexes = [idx['name'] for idx in inspector.get_indexes(table_name)]
    return index_name in indexes


def _get_column_nullable(table_name: str, column_name: str) -> bool:
    """Check if a column is nullable."""
    conn = op.get_bind()
    inspector = inspect(conn)
    columns = inspector.get_columns(table_name)
    for col in columns:
        if col['name'] == column_name:
            return col['nullable']
    return True


def upgrade() -> None:
    """Upgrade schema."""
    # Create skill_coverage table
    if not _has_table('skill_coverage'):
        op.create_table('skill_coverage',
            sa.Column('id', sa.UUID(), nullable=False),
            sa.Column('skill', sa.String(length=100), nullable=False),
            sa.Column('topic', sa.String(length=100), nullable=True),
            sa.Column('difficulty_level', sa.Integer(), nullable=False),
            sa.Column('total_questions', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('active_questions', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('used_questions', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('avg_quality_score', sa.Integer(), nullable=True),
            sa.Column('is_sufficient', sa.Boolean(), nullable=False, server_default='false'),
            sa.Column('min_required', sa.Integer(), nullable=False, server_default='5'),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
            sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
            sa.PrimaryKeyConstraint('id')
        )
    
    # Create indexes for skill_coverage
    if not _has_index('skill_coverage', 'idx_sc_skill_difficulty'):
        op.create_index('idx_sc_skill_difficulty', 'skill_coverage', ['skill', 'difficulty_level'], unique=False)
    if not _has_index('skill_coverage', 'idx_sc_skill_topic'):
        op.create_index('idx_sc_skill_topic', 'skill_coverage', ['skill', 'topic'], unique=False)
    if not _has_index('skill_coverage', 'idx_sc_unique'):
        op.create_index('idx_sc_unique', 'skill_coverage', ['skill', 'topic', 'difficulty_level'], unique=True)
    if not _has_index('skill_coverage', 'ix_skill_coverage_difficulty_level'):
        op.create_index(op.f('ix_skill_coverage_difficulty_level'), 'skill_coverage', ['difficulty_level'], unique=False)
    if not _has_index('skill_coverage', 'ix_skill_coverage_id'):
        op.create_index(op.f('ix_skill_coverage_id'), 'skill_coverage', ['id'], unique=False)
    if not _has_index('skill_coverage', 'ix_skill_coverage_skill'):
        op.create_index(op.f('ix_skill_coverage_skill'), 'skill_coverage', ['skill'], unique=False)
    if not _has_index('skill_coverage', 'ix_skill_coverage_topic'):
        op.create_index(op.f('ix_skill_coverage_topic'), 'skill_coverage', ['topic'], unique=False)

    # Create skill_coverage_history table
    if not _has_table('skill_coverage_history'):
        op.create_table('skill_coverage_history',
            sa.Column('id', sa.UUID(), nullable=False),
            sa.Column('skill', sa.String(length=100), nullable=False),
            sa.Column('topic', sa.String(length=100), nullable=True),
            sa.Column('difficulty_level', sa.Integer(), nullable=False),
            sa.Column('change_type', sa.String(length=50), nullable=False),
            sa.Column('old_total', sa.Integer(), nullable=True),
            sa.Column('new_total', sa.Integer(), nullable=True),
            sa.Column('change_reason', sa.String(length=255), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
            sa.PrimaryKeyConstraint('id')
        )
    
    # Create indexes for skill_coverage_history
    if not _has_index('skill_coverage_history', 'idx_sch_skill_date'):
        op.create_index('idx_sch_skill_date', 'skill_coverage_history', ['skill', 'created_at'], unique=False)
    if not _has_index('skill_coverage_history', 'ix_skill_coverage_history_id'):
        op.create_index(op.f('ix_skill_coverage_history_id'), 'skill_coverage_history', ['id'], unique=False)
    if not _has_index('skill_coverage_history', 'ix_skill_coverage_history_skill'):
        op.create_index(op.f('ix_skill_coverage_history_skill'), 'skill_coverage_history', ['skill'], unique=False)
    if not _has_index('skill_coverage_history', 'ix_skill_coverage_history_topic'):
        op.create_index(op.f('ix_skill_coverage_history_topic'), 'skill_coverage_history', ['topic'], unique=False)

    # Create question_usage_history table
    if not _has_table('question_usage_history'):
        op.create_table('question_usage_history',
            sa.Column('id', sa.UUID(), nullable=False),
            sa.Column('question_id', sa.UUID(), nullable=False),
            sa.Column('session_id', sa.UUID(), nullable=True),
            sa.Column('skill', sa.String(length=100), nullable=False),
            sa.Column('topic', sa.String(length=100), nullable=True),
            sa.Column('difficulty_level', sa.Integer(), nullable=False),
            sa.Column('session_type', sa.String(length=50), nullable=True),
            sa.Column('was_evaluated', sa.Boolean(), nullable=False, server_default='false'),
            sa.Column('score', sa.Integer(), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
            sa.ForeignKeyConstraint(['question_id'], ['question_bank_questions.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['session_id'], ['interview_sessions.id'], ondelete='SET NULL'),
            sa.PrimaryKeyConstraint('id')
        )
    
    # Create indexes for question_usage_history
    if not _has_index('question_usage_history', 'idx_quh_question_session'):
        op.create_index('idx_quh_question_session', 'question_usage_history', ['question_id', 'session_id'], unique=False)
    if not _has_index('question_usage_history', 'idx_quh_skill_date'):
        op.create_index('idx_quh_skill_date', 'question_usage_history', ['skill', 'created_at'], unique=False)
    if not _has_index('question_usage_history', 'ix_question_usage_history_id'):
        op.create_index(op.f('ix_question_usage_history_id'), 'question_usage_history', ['id'], unique=False)
    if not _has_index('question_usage_history', 'ix_question_usage_history_question_id'):
        op.create_index(op.f('ix_question_usage_history_question_id'), 'question_usage_history', ['question_id'], unique=False)
    if not _has_index('question_usage_history', 'ix_question_usage_history_session_id'):
        op.create_index(op.f('ix_question_usage_history_session_id'), 'question_usage_history', ['session_id'], unique=False)
    if not _has_index('question_usage_history', 'ix_question_usage_history_skill'):
        op.create_index(op.f('ix_question_usage_history_skill'), 'question_usage_history', ['skill'], unique=False)
    
    # Add columns to question_bank_questions as nullable first
    if not _has_column('question_bank_questions', 'usage_count'):
        op.add_column('question_bank_questions', sa.Column('usage_count', sa.Integer(), nullable=True))
    if not _has_column('question_bank_questions', 'last_used_at'):
        op.add_column('question_bank_questions', sa.Column('last_used_at', sa.DateTime(timezone=True), nullable=True))
    if not _has_column('question_bank_questions', 'usage_by_session'):
        op.add_column('question_bank_questions', sa.Column('usage_by_session', postgresql.JSONB(), nullable=True))
    if not _has_column('question_bank_questions', 'quality_score'):
        op.add_column('question_bank_questions', sa.Column('quality_score', sa.Integer(), nullable=True))
    if not _has_column('question_bank_questions', 'coverage_skill'):
        op.add_column('question_bank_questions', sa.Column('coverage_skill', sa.String(length=100), nullable=True))
    if not _has_column('question_bank_questions', 'coverage_topic'):
        op.add_column('question_bank_questions', sa.Column('coverage_topic', sa.String(length=100), nullable=True))
    if not _has_column('question_bank_questions', 'coverage_difficulty'):
        op.add_column('question_bank_questions', sa.Column('coverage_difficulty', sa.Integer(), nullable=True))
    
    # Set default values for existing rows
    op.execute("UPDATE question_bank_questions SET usage_count = 0 WHERE usage_count IS NULL")
    op.execute("UPDATE question_bank_questions SET usage_by_session = '[]' WHERE usage_by_session IS NULL")
    op.execute("UPDATE question_bank_questions SET quality_score = 3 WHERE quality_score IS NULL")
    
    # Now make columns NOT NULL if they are still nullable
    if _get_column_nullable('question_bank_questions', 'usage_count'):
        op.alter_column('question_bank_questions', 'usage_count', nullable=False)
    if _get_column_nullable('question_bank_questions', 'usage_by_session'):
        op.alter_column('question_bank_questions', 'usage_by_session', nullable=False)
    if _get_column_nullable('question_bank_questions', 'quality_score'):
        op.alter_column('question_bank_questions', 'quality_score', nullable=False)


def downgrade() -> None:
    """Downgrade schema."""
    if _has_column('question_bank_questions', 'coverage_difficulty'):
        op.drop_column('question_bank_questions', 'coverage_difficulty')
    if _has_column('question_bank_questions', 'coverage_topic'):
        op.drop_column('question_bank_questions', 'coverage_topic')
    if _has_column('question_bank_questions', 'coverage_skill'):
        op.drop_column('question_bank_questions', 'coverage_skill')
    if _has_column('question_bank_questions', 'quality_score'):
        op.drop_column('question_bank_questions', 'quality_score')
    if _has_column('question_bank_questions', 'usage_by_session'):
        op.drop_column('question_bank_questions', 'usage_by_session')
    if _has_column('question_bank_questions', 'last_used_at'):
        op.drop_column('question_bank_questions', 'last_used_at')
    if _has_column('question_bank_questions', 'usage_count'):
        op.drop_column('question_bank_questions', 'usage_count')
    
    if _has_index('question_usage_history', 'ix_question_usage_history_skill'):
        op.drop_index(op.f('ix_question_usage_history_skill'), table_name='question_usage_history')
    if _has_index('question_usage_history', 'ix_question_usage_history_session_id'):
        op.drop_index(op.f('ix_question_usage_history_session_id'), table_name='question_usage_history')
    if _has_index('question_usage_history', 'ix_question_usage_history_question_id'):
        op.drop_index(op.f('ix_question_usage_history_question_id'), table_name='question_usage_history')
    if _has_index('question_usage_history', 'ix_question_usage_history_id'):
        op.drop_index(op.f('ix_question_usage_history_id'), table_name='question_usage_history')
    if _has_index('question_usage_history', 'idx_quh_skill_date'):
        op.drop_index('idx_quh_skill_date', table_name='question_usage_history')
    if _has_index('question_usage_history', 'idx_quh_question_session'):
        op.drop_index('idx_quh_question_session', table_name='question_usage_history')
    if _has_table('question_usage_history'):
        op.drop_table('question_usage_history')
    
    if _has_index('skill_coverage_history', 'ix_skill_coverage_history_topic'):
        op.drop_index(op.f('ix_skill_coverage_history_topic'), table_name='skill_coverage_history')
    if _has_index('skill_coverage_history', 'ix_skill_coverage_history_skill'):
        op.drop_index(op.f('ix_skill_coverage_history_skill'), table_name='skill_coverage_history')
    if _has_index('skill_coverage_history', 'ix_skill_coverage_history_id'):
        op.drop_index(op.f('ix_skill_coverage_history_id'), table_name='skill_coverage_history')
    if _has_index('skill_coverage_history', 'idx_sch_skill_date'):
        op.drop_index('idx_sch_skill_date', table_name='skill_coverage_history')
    if _has_table('skill_coverage_history'):
        op.drop_table('skill_coverage_history')
    
    if _has_index('skill_coverage', 'ix_skill_coverage_topic'):
        op.drop_index(op.f('ix_skill_coverage_topic'), table_name='skill_coverage')
    if _has_index('skill_coverage', 'ix_skill_coverage_skill'):
        op.drop_index(op.f('ix_skill_coverage_skill'), table_name='skill_coverage')
    if _has_index('skill_coverage', 'ix_skill_coverage_id'):
        op.drop_index(op.f('ix_skill_coverage_id'), table_name='skill_coverage')
    if _has_index('skill_coverage', 'ix_skill_coverage_difficulty_level'):
        op.drop_index(op.f('ix_skill_coverage_difficulty_level'), table_name='skill_coverage')
    if _has_index('skill_coverage', 'idx_sc_unique'):
        op.drop_index('idx_sc_unique', table_name='skill_coverage')
    if _has_index('skill_coverage', 'idx_sc_skill_topic'):
        op.drop_index('idx_sc_skill_topic', table_name='skill_coverage')
    if _has_index('skill_coverage', 'idx_sc_skill_difficulty'):
        op.drop_index('idx_sc_skill_difficulty', table_name='skill_coverage')
    if _has_table('skill_coverage'):
        op.drop_table('skill_coverage')
