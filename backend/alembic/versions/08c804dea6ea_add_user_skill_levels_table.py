"""add_user_skill_levels_table

Revision ID: 08c804dea6ea
Revises: 6e29f6a1ad8c
Create Date: 2026-12-16

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = '08c804dea6ea'
down_revision: Union[str, Sequence[str], None] = 'a60f4114f468'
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
    # Create user_skill_levels table
    if not _has_table('user_skill_levels'):
        op.create_table(
            'user_skill_levels',
            sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column('user_id', UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True),
            sa.Column('skill_id', sa.Integer(), sa.ForeignKey('skills.id', ondelete='CASCADE'), nullable=False, index=True),
            sa.Column('level', sa.Integer(), nullable=False, default=2),
            sa.Column('overall_level', sa.Integer(), nullable=True),  # For project questions
            sa.Column('last_score', sa.Float(), nullable=True),
            sa.Column('ewma_score', sa.Float(), nullable=True),  # Exponentially weighted moving average
            sa.Column('interviews_count', sa.Integer(), nullable=False, default=0),
            sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        )
        # Unique constraint on user_id + skill_id (also creates index)
        op.create_unique_constraint(
            'uq_user_skill_levels_user_skill',
            'user_skill_levels',
            ['user_id', 'skill_id']
        )
        # Additional indexes are created by the unique constraint and FK indexes
        # No need for separate indexes


def downgrade() -> None:
    """Downgrade schema."""
    if _has_table('user_skill_levels'):
        # Drop unique constraint
        conn = op.get_bind()
        inspector = inspect(conn)
        for constraint in inspector.get_unique_constraints('user_skill_levels'):
            if constraint['name'] == 'uq_user_skill_levels_user_skill':
                op.drop_constraint('uq_user_skill_levels_user_skill', 'user_skill_levels', type_='unique')
                break
        op.drop_table('user_skill_levels')