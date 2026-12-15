"""change_key_points_to_json

Revision ID: 6e29f6a1ad8c
Revises: d510b98c38cc
Create Date: 2026-12-15 01:52:11.459162

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = '6e29f6a1ad8c'
down_revision: Union[str, Sequence[str], None] = 'd510b98c38cc'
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
    if _has_table('question_bank_questions') and _has_column('question_bank_questions', 'key_points'):
        # Check if column is still ARRAY type (not already JSON)
        conn = op.get_bind()
        inspector = inspect(conn)
        columns = inspector.get_columns('question_bank_questions')
        for col in columns:
            if col['name'] == 'key_points':
                col_type = str(col['type']).upper()
                if 'ARRAY' in col_type or 'TEXT[]' in col_type:
                    # Drop the default first, then change type with proper handling of empty arrays
                    op.execute("ALTER TABLE question_bank_questions ALTER COLUMN key_points DROP DEFAULT")
                    op.execute("ALTER TABLE question_bank_questions ALTER COLUMN key_points TYPE JSON USING (CASE WHEN array_length(key_points, 1) IS NULL OR array_length(key_points, 1) = 0 THEN '[]'::json ELSE array_to_string(key_points, ',')::json END)")
                    op.execute("ALTER TABLE question_bank_questions ALTER COLUMN key_points SET DEFAULT '[]'::json")
                break


def downgrade() -> None:
    """Downgrade schema."""
    if _has_table('question_bank_questions') and _has_column('question_bank_questions', 'key_points'):
        conn = op.get_bind()
        inspector = inspect(conn)
        columns = inspector.get_columns('question_bank_questions')
        for col in columns:
            if col['name'] == 'key_points':
                col_type = str(col['type']).upper()
                if 'JSON' in col_type:
                    op.execute("ALTER TABLE question_bank_questions ALTER COLUMN key_points DROP DEFAULT")
                    op.execute("ALTER TABLE question_bank_questions ALTER COLUMN key_points TYPE TEXT[] USING (CASE WHEN key_points = '[]'::json THEN '{}'::text[] ELSE string_to_array(key_points::text, ',') END)")
                    op.execute("ALTER TABLE question_bank_questions ALTER COLUMN key_points SET DEFAULT '{}'::text[]")
                break
