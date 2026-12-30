"""change_expected_concepts_to_json

Revision ID: 8f3b2c1d9e8f
Revises: 6e29f6a1ad8c
Create Date: 2026-12-15 02:03:45.123456

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = '8f3b2c1d9e8f'
down_revision: Union[str, Sequence[str], None] = '6e29f6a1ad8c'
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
    if _has_table('question_bank_questions') and _has_column('question_bank_questions', 'expected_concepts'):
        # Check if column is still ARRAY type (not already JSON)
        conn = op.get_bind()
        inspector = inspect(conn)
        columns = inspector.get_columns('question_bank_questions')
        for col in columns:
            if col['name'] == 'expected_concepts':
                col_type = str(col['type']).upper()
                if 'ARRAY' in col_type or 'TEXT[]' in col_type:
                    op.execute("ALTER TABLE question_bank_questions ALTER COLUMN expected_concepts DROP DEFAULT")
                    op.execute("""
                        ALTER TABLE question_bank_questions 
                        ALTER COLUMN expected_concepts TYPE JSON 
                        USING (
                            CASE 
                                WHEN expected_concepts IS NULL OR array_length(expected_concepts, 1) IS NULL OR array_length(expected_concepts, 1) = 0 
                                THEN '[]'::json 
                                ELSE 
                                    to_json(expected_concepts) 
                            END
                        )
                    """)
                    op.execute("ALTER TABLE question_bank_questions ALTER COLUMN expected_concepts SET DEFAULT '[]'::json")
                break


def downgrade() -> None:
    """Downgrade schema."""
    if _has_table('question_bank_questions') and _has_column('question_bank_questions', 'expected_concepts'):
        conn = op.get_bind()
        inspector = inspect(conn)
        columns = inspector.get_columns('question_bank_questions')
        for col in columns:
            if col['name'] == 'expected_concepts':
                col_type = str(col['type']).upper()
                if 'JSON' in col_type:
                    op.execute("ALTER TABLE question_bank_questions ALTER COLUMN expected_concepts DROP DEFAULT")
                    op.execute("""
                        ALTER TABLE question_bank_questions 
                        ALTER COLUMN expected_concepts TYPE TEXT[] 
                        USING (
                            CASE 
                                WHEN expected_concepts = '[]'::json 
                                THEN '{}'::text[] 
                                ELSE 
                                    (regexp_replace(expected_concepts::text, '^\[|\]$', '', 'g'))::text[]
                            END
                        )
                    """)
                    op.execute("ALTER TABLE question_bank_questions ALTER COLUMN expected_concepts SET DEFAULT '{}'::text[]")
                break
