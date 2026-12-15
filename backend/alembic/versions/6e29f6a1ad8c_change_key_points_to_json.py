"""change_key_points_to_json

Revision ID: 6e29f6a1ad8c
Revises: d510b98c38cc
Create Date: 2026-12-15 01:52:11.459162

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '6e29f6a1ad8c'
down_revision: Union[str, Sequence[str], None] = 'd510b98c38cc'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Drop the default first, then change type with proper handling of empty arrays
    op.execute("ALTER TABLE question_bank_questions ALTER COLUMN key_points DROP DEFAULT")
    op.execute("ALTER TABLE question_bank_questions ALTER COLUMN key_points TYPE JSON USING (CASE WHEN array_length(key_points, 1) IS NULL OR array_length(key_points, 1) = 0 THEN '[]'::json ELSE array_to_string(key_points, ',')::json END)")
    op.execute("ALTER TABLE question_bank_questions ALTER COLUMN key_points SET DEFAULT '[]'::json")


def downgrade() -> None:
    """Downgrade schema."""
    # Change key_points back to ARRAY(Text)
    op.execute("ALTER TABLE question_bank_questions ALTER COLUMN key_points DROP DEFAULT")
    op.execute("ALTER TABLE question_bank_questions ALTER COLUMN key_points TYPE TEXT[] USING (CASE WHEN key_points = '[]'::json THEN '{}'::text[] ELSE string_to_array(key_points::text, ',') END)")
    op.execute("ALTER TABLE question_bank_questions ALTER COLUMN key_points SET DEFAULT '{}'::text[]")
