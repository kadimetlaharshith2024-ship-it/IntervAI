"""Add version_num, last_reviewed, time_sensitive, review_status to question_bank_questions

Revision ID: 988ff725a6d2
Revises: d9f36259be18
Create Date: 2026-12-06 22:04:19.967389

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects.postgresql import ENUM


# revision identifiers, used by Alembic.
revision: str = '988ff725a6d2'
down_revision: Union[str, Sequence[str], None] = 'd9f36259be18'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_type(type_name: str) -> bool:
    """Check if a PostgreSQL enum type exists."""
    conn = op.get_bind()
    result = conn.execute(sa.text(
        "SELECT 1 FROM pg_type WHERE typname = :name"
    ), {"name": type_name})
    return result.scalar() is not None


def _has_column(table_name: str, column_name: str) -> bool:
    """Check if a column exists in a table."""
    conn = op.get_bind()
    inspector = inspect(conn)
    columns = [col['name'] for col in inspector.get_columns(table_name)]
    return column_name in columns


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
    # Create enum type first if it doesn't exist
    if not _has_type('review_status_enum'):
        op.execute("CREATE TYPE review_status_enum AS ENUM ('draft', 'reviewed', 'approved', 'deprecated', 'pending')")
    
    # Add columns as nullable first if they don't exist
    if not _has_column('question_bank_questions', 'version_num'):
        op.add_column('question_bank_questions', sa.Column('version_num', sa.Integer(), nullable=True))
    if not _has_column('question_bank_questions', 'last_reviewed'):
        op.add_column('question_bank_questions', sa.Column('last_reviewed', sa.DateTime(timezone=True), nullable=True))
    if not _has_column('question_bank_questions', 'time_sensitive'):
        op.add_column('question_bank_questions', sa.Column('time_sensitive', sa.Boolean(), nullable=True))
    if not _has_column('question_bank_questions', 'review_status'):
        op.add_column('question_bank_questions', sa.Column('review_status', ENUM('draft', 'reviewed', 'approved', 'deprecated', 'pending', name='review_status_enum', create_type=False), nullable=True))
    
    # Update existing rows with default values
    op.execute("UPDATE question_bank_questions SET version_num = 1 WHERE version_num IS NULL")
    op.execute("UPDATE question_bank_questions SET time_sensitive = false WHERE time_sensitive IS NULL")
    op.execute("UPDATE question_bank_questions SET review_status = 'draft' WHERE review_status IS NULL")
    
    # Now make columns non-nullable if they are still nullable
    if _get_column_nullable('question_bank_questions', 'version_num'):
        op.alter_column('question_bank_questions', 'version_num', nullable=False)
    if _get_column_nullable('question_bank_questions', 'time_sensitive'):
        op.alter_column('question_bank_questions', 'time_sensitive', nullable=False)
    if _get_column_nullable('question_bank_questions', 'review_status'):
        op.alter_column('question_bank_questions', 'review_status', nullable=False)


def downgrade() -> None:
    """Downgrade schema."""
    if _has_column('question_bank_questions', 'review_status'):
        op.drop_column('question_bank_questions', 'review_status')
    if _has_column('question_bank_questions', 'time_sensitive'):
        op.drop_column('question_bank_questions', 'time_sensitive')
    if _has_column('question_bank_questions', 'last_reviewed'):
        op.drop_column('question_bank_questions', 'last_reviewed')
    if _has_column('question_bank_questions', 'version_num'):
        op.drop_column('question_bank_questions', 'version_num')
    if _has_type('review_status_enum'):
        op.execute("DROP TYPE IF EXISTS review_status_enum")
