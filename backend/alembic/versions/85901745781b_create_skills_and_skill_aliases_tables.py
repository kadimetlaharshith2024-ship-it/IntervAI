"""create_skills_and_skill_aliases_tables

Revision ID: 85901745781b
Revises: 905af2365dd4
Create Date: 2026-12-15 00:09:03.804680

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


# revision identifiers, used by Alembic.
revision: str = '85901745781b'
down_revision: Union[str, Sequence[str], None] = '905af2365dd4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Rename 'name' column to 'canonical_name' in existing skills table
    op.alter_column('skills', 'name', new_column_name='canonical_name')
    
    # Ensure canonical_name is unique and not null (it should already be)
    op.alter_column('skills', 'canonical_name', nullable=False)
    op.create_index(op.f('ix_skills_canonical_name'), 'skills', ['canonical_name'], unique=True)
    op.create_index(op.f('ix_skills_category'), 'skills', ['category'], unique=False)
    
    # Add created_at column to skills if not exists
    op.add_column('skills', sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False))

    # Create skill_aliases table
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
    op.add_column('question_bank_questions', sa.Column('skill_id', sa.Integer(), sa.ForeignKey('skills.id', ondelete='SET NULL'), nullable=True))
    op.create_index(op.f('ix_question_bank_questions_skill_id'), 'question_bank_questions', ['skill_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    # Remove skill_id from question_bank_questions
    op.drop_index(op.f('ix_question_bank_questions_skill_id'), table_name='question_bank_questions')
    op.drop_column('question_bank_questions', 'skill_id')

    # Drop skill_aliases table
    op.drop_index(op.f('ix_skill_aliases_skill_id'), table_name='skill_aliases')
    op.drop_index(op.f('ix_skill_aliases_alias'), table_name='skill_aliases')
    op.drop_table('skill_aliases')

    # Revert skills table changes
    op.drop_index(op.f('ix_skills_category'), table_name='skills')
    op.drop_index(op.f('ix_skills_canonical_name'), table_name='skills')
    op.drop_column('skills', 'created_at')
    op.alter_column('skills', 'canonical_name', new_column_name='name')