"""add_skill_id_to_questions_and_migrate

Revision ID: 878dbc538826
Revises: 85901745781b
Create Date: 2026-12-15 00:22:34.028172

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import text


# revision identifiers, used by Alembic.
revision: str = '878dbc538826'
down_revision: Union[str, Sequence[str], None] = '85901745781b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def normalize_skill(text: str) -> str:
    """Normalize a skill name for matching."""
    import re
    cleaned = text.lower().strip()
    cleaned = cleaned.replace('_', ' ').replace('-', ' ')
    cleaned = re.sub(r'\s+', ' ', cleaned)
    return cleaned


def upgrade() -> None:
    """Upgrade schema: populate skill_id by matching skill names."""
    conn = op.get_bind()
    
    # Build a mapping from normalized skill name to skill_id
    # First get all skills from the skills table
    skills = conn.execute(text("SELECT id, canonical_name FROM skills")).fetchall()
    
    # Build mapping from normalized canonical_name to id
    skill_map = {}
    for skill_id, canonical_name in skills:
        norm = canonical_name.lower().strip()
        norm = norm.replace('_', ' ').replace('-', ' ')
        norm = ' '.join(norm.split())
        skill_map[norm] = skill_id
    
    # Also build mapping from aliases
    aliases = conn.execute(text("SELECT alias, skill_id FROM skill_aliases")).fetchall()
    for alias, skill_id in aliases:
        norm = alias.lower().strip()
        if norm not in skill_map:
            skill_map[norm] = skill_id
    
    # Get all questions
    questions = conn.execute(text("SELECT id, skill FROM question_bank_questions")).fetchall()
    
    # Update each question's skill_id
    updated = 0
    for q_id, skill in questions:
        norm_skill = skill.lower().strip()
        norm_skill = norm_skill.replace('_', ' ').replace('-', ' ')
        norm_skill = ' '.join(norm_skill.split())
        
        skill_id = skill_map.get(norm_skill)
        if skill_id:
            conn.execute(
                text("UPDATE question_bank_questions SET skill_id = :skill_id WHERE id = :q_id"),
                {"skill_id": skill_id, "q_id": q_id}
            )
            updated += 1
        else:
            # Try alias matching for common variants
            print(f"WARNING: No skill_id found for question {q_id} with skill '{skill}'")
    
    print(f"Updated {updated} questions with skill_id")


def downgrade() -> None:
    """Downgrade schema: clear skill_id column."""
    conn = op.get_bind()
    conn.execute(text("UPDATE question_bank_questions SET skill_id = NULL"))
    print("Cleared skill_id column")

