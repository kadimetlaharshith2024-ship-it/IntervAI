"""add_updated_at_to_interview_sessions

Revision ID: 5213dd9dd373
Revises: d4e5f6a7b8c9
Create Date: 2026-12-18

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = '5213dd9dd373'
down_revision: Union[str, Sequence[str], None] = 'd4e5f6a7b8c9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(table_name: str) -> bool:
    conn = op.get_bind()
    inspector = inspect(conn)
    return table_name in inspector.get_table_names()


def _has_column(table_name: str, column_name: str) -> bool:
    conn = op.get_bind()
    inspector = inspect(conn)
    columns = [col['name'] for col in inspector.get_columns(table_name)]
    return column_name in columns


def upgrade() -> None:
    """Upgrade schema."""
    if _has_table('interview_sessions') and not _has_column('interview_sessions', 'updated_at'):
        op.add_column('interview_sessions', sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), onupdate=sa.text('now()'), nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    if _has_table('interview_sessions') and _has_column('interview_sessions', 'updated_at'):
        op.drop_column('interview_sessions', 'updated_at')