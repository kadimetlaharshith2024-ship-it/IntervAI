"""Add question_type field to InterviewQuestion

Revision ID: d9f36259be18
Revises: d2e178ae4d3c
Create Date: 2026-12-05 00:25:53.274736

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'd9f36259be18'
down_revision: Union[str, Sequence[str], None] = 'd2e178ae4d3c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table_name: str, column_name: str) -> bool:
    """Check if a column exists in a table."""
    conn = op.get_bind()
    inspector = inspect(conn)
    columns = [col['name'] for col in inspector.get_columns(table_name)]
    return column_name in columns


def upgrade() -> None:
    """Upgrade schema."""
    if not _has_column('interview_questions', 'question_type'):
        op.add_column('interview_questions', sa.Column('question_type', sa.String(length=20), nullable=True))
        op.execute("UPDATE interview_questions SET question_type = 'skills' WHERE question_type IS NULL")
        op.alter_column('interview_questions', 'question_type', nullable=False)


def downgrade() -> None:
    """Downgrade schema."""
    if _has_column('interview_questions', 'question_type'):
        op.drop_column('interview_questions', 'question_type')
