"""add_display_name_to_skills

Revision ID: a60f4114f468
Revises: a78f4759c34d
Create Date: 2026-12-16 00:56:23.740192

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'a60f4114f468'
down_revision: Union[str, Sequence[str], None] = 'a78f4759c34d'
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
    if _has_table('skills') and not _has_column('skills', 'display_name'):
        op.add_column('skills', sa.Column('display_name', sa.String(100), nullable=True))
        
        # Populate display_name with TitleCase version of canonical_name
        op.execute("""
            UPDATE skills 
            SET display_name = initcap(canonical_name)
            WHERE display_name IS NULL
        """)


def downgrade() -> None:
    """Downgrade schema."""
    if _has_table('skills') and _has_column('skills', 'display_name'):
        op.drop_column('skills', 'display_name')
