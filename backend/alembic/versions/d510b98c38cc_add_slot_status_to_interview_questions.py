"""add_slot_status_to_interview_questions

Revision ID: d510b98c38cc
Revises: a74a40c9bd7e
Create Date: 2026-12-15 01:46:18.502802

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'd510b98c38cc'
down_revision: Union[str, Sequence[str], None] = 'a74a40c9bd7e'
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


def upgrade() -> None:
    """Upgrade schema."""
    if _has_table('interview_questions'):
        if not _has_column('interview_questions', 'slot_status'):
            op.add_column(
                'interview_questions',
                sa.Column('slot_status', sa.String(20), nullable=False, server_default='PENDING')
            )
        if not _has_column('interview_questions', 'slot_position'):
            op.add_column(
                'interview_questions',
                sa.Column('slot_position', sa.Integer(), nullable=True)
            )
        if not _has_column('interview_questions', 'generation_error'):
            op.add_column(
                'interview_questions',
                sa.Column('generation_error', sa.Text(), nullable=True)
            )


def downgrade() -> None:
    """Downgrade schema."""
    if _has_table('interview_questions'):
        if _has_column('interview_questions', 'generation_error'):
            op.drop_column('interview_questions', 'generation_error')
        if _has_column('interview_questions', 'slot_position'):
            op.drop_column('interview_questions', 'slot_position')
        if _has_column('interview_questions', 'slot_status'):
            op.drop_column('interview_questions', 'slot_status')
