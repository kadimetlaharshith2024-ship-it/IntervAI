"""Add question bank tables

Revision ID: d0ae2ce4e9da
Revises: 1e53c0a58334
Create Date: 2026-12-04 23:41:50.216007

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'd0ae2ce4e9da'
down_revision: Union[str, Sequence[str], None] = '1e53c0a58334'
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


def upgrade() -> None:
    """Upgrade schema."""
    # Create question_bank_import_logs table
    if not _has_table('question_bank_import_logs'):
        op.create_table('question_bank_import_logs',
            sa.Column('id', sa.UUID(), nullable=False),
            sa.Column('source_file', sa.String(length=255), nullable=False),
            sa.Column('total_questions', sa.Integer(), nullable=False),
            sa.Column('imported_count', sa.Integer(), nullable=False),
            sa.Column('skipped_count', sa.Integer(), nullable=False),
            sa.Column('error_count', sa.Integer(), nullable=False),
            sa.Column('errors', sa.JSON(), nullable=True),
            sa.Column('status', sa.String(length=30), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
            sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
            sa.PrimaryKeyConstraint('id')
        )
    
    if not _has_index('question_bank_import_logs', 'ix_question_bank_import_logs_id'):
        op.create_index(op.f('ix_question_bank_import_logs_id'), 'question_bank_import_logs', ['id'], unique=False)

    # Create question_bank_questions table
    if not _has_table('question_bank_questions'):
        op.create_table('question_bank_questions',
            sa.Column('id', sa.UUID(), nullable=False),
            sa.Column('question_id', sa.String(length=50), nullable=False),
            sa.Column('skill', sa.String(length=100), nullable=False),
            sa.Column('topic', sa.String(length=100), nullable=False),
            sa.Column('difficulty_level', sa.Integer(), nullable=False),
            sa.Column('question_type', sa.String(length=50), nullable=False),
            sa.Column('question', sa.Text(), nullable=False),
            sa.Column('expected_concepts', sa.ARRAY(sa.Text()), nullable=False),
            sa.Column('evaluation_rubric', sa.JSON(), nullable=True),
            sa.Column('is_active', sa.Boolean(), nullable=False),
            sa.Column('version', sa.Integer(), nullable=False),
            sa.Column('source', sa.String(length=50), nullable=True),
            sa.Column('author', sa.String(length=100), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
            sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
            sa.PrimaryKeyConstraint('id')
        )
    
    # Create indexes for question_bank_questions
    if not _has_index('question_bank_questions', 'idx_qb_active'):
        op.create_index('idx_qb_active', 'question_bank_questions', ['is_active'], unique=False)
    if not _has_index('question_bank_questions', 'idx_qb_question_id'):
        op.create_index('idx_qb_question_id', 'question_bank_questions', ['question_id'], unique=True)
    if not _has_index('question_bank_questions', 'idx_qb_skill_difficulty'):
        op.create_index('idx_qb_skill_difficulty', 'question_bank_questions', ['skill', 'difficulty_level'], unique=False)
    if not _has_index('question_bank_questions', 'idx_qb_skill_topic'):
        op.create_index('idx_qb_skill_topic', 'question_bank_questions', ['skill', 'topic'], unique=False)
    if not _has_index('question_bank_questions', 'ix_question_bank_questions_difficulty_level'):
        op.create_index(op.f('ix_question_bank_questions_difficulty_level'), 'question_bank_questions', ['difficulty_level'], unique=False)
    if not _has_index('question_bank_questions', 'ix_question_bank_questions_id'):
        op.create_index(op.f('ix_question_bank_questions_id'), 'question_bank_questions', ['id'], unique=False)
    if not _has_index('question_bank_questions', 'ix_question_bank_questions_question_id'):
        op.create_index(op.f('ix_question_bank_questions_question_id'), 'question_bank_questions', ['question_id'], unique=True)
    if not _has_index('question_bank_questions', 'ix_question_bank_questions_skill'):
        op.create_index(op.f('ix_question_bank_questions_skill'), 'question_bank_questions', ['skill'], unique=False)

    # Create candidate_question_history table
    if not _has_table('candidate_question_history'):
        op.create_table('candidate_question_history',
            sa.Column('id', sa.UUID(), nullable=False),
            sa.Column('candidate_id', sa.UUID(), nullable=False),
            sa.Column('question_bank_question_id', sa.UUID(), nullable=False),
            sa.Column('session_id', sa.UUID(), nullable=True),
            sa.Column('asked_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
            sa.Column('was_evaluated', sa.Boolean(), nullable=False),
            sa.Column('score', sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(['candidate_id'], ['users.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['question_bank_question_id'], ['question_bank_questions.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['session_id'], ['interview_sessions.id'], ondelete='SET NULL'),
            sa.PrimaryKeyConstraint('id')
        )
    
    # Create indexes for candidate_question_history
    if not _has_index('candidate_question_history', 'idx_cqh_candidate'):
        op.create_index('idx_cqh_candidate', 'candidate_question_history', ['candidate_id'], unique=False)
    if not _has_index('candidate_question_history', 'idx_cqh_candidate_question'):
        op.create_index('idx_cqh_candidate_question', 'candidate_question_history', ['candidate_id', 'question_bank_question_id'], unique=True)
    if not _has_index('candidate_question_history', 'ix_candidate_question_history_candidate_id'):
        op.create_index(op.f('ix_candidate_question_history_candidate_id'), 'candidate_question_history', ['candidate_id'], unique=False)
    if not _has_index('candidate_question_history', 'ix_candidate_question_history_id'):
        op.create_index(op.f('ix_candidate_question_history_id'), 'candidate_question_history', ['id'], unique=False)
    if not _has_index('candidate_question_history', 'ix_candidate_question_history_question_bank_question_id'):
        op.create_index(op.f('ix_candidate_question_history_question_bank_question_id'), 'candidate_question_history', ['question_bank_question_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    if _has_index('candidate_question_history', 'ix_candidate_question_history_question_bank_question_id'):
        op.drop_index(op.f('ix_candidate_question_history_question_bank_question_id'), table_name='candidate_question_history')
    if _has_index('candidate_question_history', 'ix_candidate_question_history_id'):
        op.drop_index(op.f('ix_candidate_question_history_id'), table_name='candidate_question_history')
    if _has_index('candidate_question_history', 'ix_candidate_question_history_candidate_id'):
        op.drop_index(op.f('ix_candidate_question_history_candidate_id'), table_name='candidate_question_history')
    if _has_index('candidate_question_history', 'idx_cqh_candidate_question'):
        op.drop_index('idx_cqh_candidate_question', table_name='candidate_question_history')
    if _has_index('candidate_question_history', 'idx_cqh_candidate'):
        op.drop_index('idx_cqh_candidate', table_name='candidate_question_history')
    if _has_table('candidate_question_history'):
        op.drop_table('candidate_question_history')
    
    if _has_index('question_bank_questions', 'ix_question_bank_questions_skill'):
        op.drop_index(op.f('ix_question_bank_questions_skill'), table_name='question_bank_questions')
    if _has_index('question_bank_questions', 'ix_question_bank_questions_question_id'):
        op.drop_index(op.f('ix_question_bank_questions_question_id'), table_name='question_bank_questions')
    if _has_index('question_bank_questions', 'ix_question_bank_questions_is_active'):
        op.drop_index(op.f('ix_question_bank_questions_is_active'), table_name='question_bank_questions')
    if _has_index('question_bank_questions', 'ix_question_bank_questions_id'):
        op.drop_index(op.f('ix_question_bank_questions_id'), table_name='question_bank_questions')
    if _has_index('question_bank_questions', 'ix_question_bank_questions_difficulty_level'):
        op.drop_index(op.f('ix_question_bank_questions_difficulty_level'), table_name='question_bank_questions')
    if _has_index('question_bank_questions', 'idx_qb_skill_topic'):
        op.drop_index('idx_qb_skill_topic', table_name='question_bank_questions')
    if _has_index('question_bank_questions', 'idx_qb_skill_difficulty'):
        op.drop_index('idx_qb_skill_difficulty', table_name='question_bank_questions')
    if _has_index('question_bank_questions', 'idx_qb_question_id'):
        op.drop_index('idx_qb_question_id', table_name='question_bank_questions')
    if _has_index('question_bank_questions', 'idx_qb_active'):
        op.drop_index('idx_qb_active', table_name='question_bank_questions')
    if _has_table('question_bank_questions'):
        op.drop_table('question_bank_questions')
    
    if _has_index('question_bank_import_logs', 'ix_question_bank_import_logs_id'):
        op.drop_index(op.f('ix_question_bank_import_logs_id'), table_name='question_bank_import_logs')
    if _has_table('question_bank_import_logs'):
        op.drop_table('question_bank_import_logs')
