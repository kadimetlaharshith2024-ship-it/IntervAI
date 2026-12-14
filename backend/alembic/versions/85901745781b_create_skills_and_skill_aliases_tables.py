"""create_skills_and_skill_aliases_tables

Revision ID: 85901745781b
Revises: 905af2365dd4
Create Date: 2026-12-15 00:09:03.804680

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = '85901745781b'
down_revision: Union[str, Sequence[str], None] = '905af2365dd4'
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
    # Create skills table if it doesn't exist
    if not _has_table('skills'):
        op.create_table(
            'skills',
            sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column('canonical_name', sa.String(length=100), nullable=False, unique=True),
            sa.Column('category', sa.String(length=50), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        )
        op.create_index(op.f('ix_skills_canonical_name'), 'skills', ['canonical_name'], unique=True)
        op.create_index(op.f('ix_skills_category'), 'skills', ['category'], unique=False)
    else:
        # Table exists, check if we need to rename 'name' to 'canonical_name'
        if _has_column('skills', 'name') and not _has_column('skills', 'canonical_name'):
            op.alter_column('skills', 'name', new_column_name='canonical_name')
        
        # Ensure canonical_name is unique and not null
        if _has_column('skills', 'canonical_name'):
            op.alter_column('skills', 'canonical_name', nullable=False)
            if not _has_index('skills', 'ix_skills_canonical_name'):
                op.create_index(op.f('ix_skills_canonical_name'), 'skills', ['canonical_name'], unique=True)
        
        # Add category index if missing
        if _has_column('skills', 'category') and not _has_index('skills', 'ix_skills_category'):
            op.create_index(op.f('ix_skills_category'), 'skills', ['category'], unique=False)
        
        # Add created_at column if missing
        if not _has_column('skills', 'created_at'):
            op.add_column('skills', sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False))

    # Create skill_aliases table
    if not _has_table('skill_aliases'):
        op.create_table(
            'skill_aliases',
            sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column('alias', sa.String(length=200), nullable=False, unique=True),
            sa.Column('skill_id', sa.Integer(), sa.ForeignKey('skills.id', ondelete='CASCADE'), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        )
        op.create_index(op.f('ix_skill_aliases_alias'), 'skill_aliases', ['alias'], unique=True)
        op.create_index(op.f('ix_skill_aliases_skill_id'), 'skill_aliases', ['skill_id'], unique=False)

    # Add skill_id column to question_bank_questions (nullable initially for migration)
    if _has_table('question_bank_questions') and not _has_column('question_bank_questions', 'skill_id'):
        op.add_column('question_bank_questions', sa.Column('skill_id', sa.Integer(), sa.ForeignKey('skills.id', ondelete='SET NULL'), nullable=True))
        if not _has_index('question_bank_questions', 'ix_question_bank_questions_skill_id'):
            op.create_index(op.f('ix_question_bank_questions_skill_id'), 'question_bank_questions', ['skill_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    # Remove skill_id from question_bank_questions
    if _has_column('question_bank_questions', 'skill_id'):
        if _has_index('question_bank_questions', 'ix_question_bank_questions_skill_id'):
            op.drop_index(op.f('ix_question_bank_questions_skill_id'), table_name='question_bank_questions')
        op.drop_column('question_bank_questions', 'skill_id')

    # Drop skill_aliases table
    if _has_table('skill_aliases'):
        if _has_index('skill_aliases', 'ix_skill_aliases_skill_id'):
            op.drop_index(op.f('ix_skill_aliases_skill_id'), table_name='skill_aliases')
        if _has_index('skill_aliases', 'ix_skill_aliases_alias'):
            op.drop_index(op.f('ix_skill_aliases_alias'), table_name='skill_aliases')
        op.drop_table('skill_aliases')

    # Revert skills table changes
    if _has_table('skills'):
        if _has_index('skills', 'ix_skills_category'):
            op.drop_index(op.f('ix_skills_category'), table_name='skills')
        if _has_index('skills', 'ix_skills_canonical_name'):
            op.drop_index(op.f('ix_skills_canonical_name'), table_name='skills')
        if _has_column('skills', 'created_at'):
            op.drop_column('skills', 'created_at')
        if _has_column('skills', 'canonical_name') and not _has_column('skills', 'name'):
            op.alter_column('skills', 'canonical_name', new_column_name='name')
