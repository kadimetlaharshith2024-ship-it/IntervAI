"""change_expected_concepts_to_json

Revision ID: 8f3b2c1d9e8f
Revises: 6e29f6a1ad8c
Create Date: 2026-12-15 02:03:45.123456

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8f3b2c1d9e8f'
down_revision: Union[str, Sequence[str], None] = '6e29f6a1ad8c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Change expected_concepts from ARRAY(Text) to JSON
    op.execute("ALTER TABLE question_bank_questions ALTER COLUMN expected_concepts DROP DEFAULT")
    
    # Use a simpler approach: convert array to JSON via text representation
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


def downgrade() -> None:
    """Downgrade schema."""
    # Change expected_concepts back to ARRAY(Text)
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
