"""add_question_difficulty_and_validation_details

Revision ID: e1f2a3b4c5d6
Revises: c1d2e3f4a5b6
Create Date: 2026-10-17 21:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'e1f2a3b4c5d6'
down_revision: Union[str, Sequence[str], None] = 'c1d2e3f4a5b6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table_name: str, column_name: str) -> bool:
    """Check if a column exists in a table."""
    conn = op.get_bind()
    inspector = inspect(conn)
    columns = [col['name'] for col in inspector.get_columns(table_name)]
    return column_name in columns


def upgrade() -> None:
    """
    Add nullable assessed_difficulty, rubric_version, and validation_details columns to interview_questions.
    Preserves all existing interview records.
    """
    if not _has_column('interview_questions', 'assessed_difficulty'):
        op.add_column('interview_questions', sa.Column('assessed_difficulty', sa.Integer(), nullable=True))
    if not _has_column('interview_questions', 'rubric_version'):
        op.add_column('interview_questions', sa.Column('rubric_version', sa.String(length=50), nullable=True, server_default='v2.0-canonical-5level'))
    if not _has_column('interview_questions', 'validation_details'):
        op.add_column('interview_questions', sa.Column('validation_details', sa.JSON(), nullable=True))


def downgrade() -> None:
    """
    Remove assessed_difficulty, rubric_version, and validation_details columns from interview_questions.
    """
    if _has_column('interview_questions', 'validation_details'):
        op.drop_column('interview_questions', 'validation_details')
    if _has_column('interview_questions', 'rubric_version'):
        op.drop_column('interview_questions', 'rubric_version')
    if _has_column('interview_questions', 'assessed_difficulty'):
        op.drop_column('interview_questions', 'assessed_difficulty')
