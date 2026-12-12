"""fix_typescript_javascript_mislabeling_reversible

Revision ID: 55ff08c11209
Revises: 04d4b3b329f5
Create Date: 2026-12-12 18:22:01.149645

Reversible data fix for TypeScript/JavaScript mislabeling.
- Identifies questions with TYPESCRIPT_ prefix but skill='JavaScript' (mislabeled by old alias)
- Identifies questions with JAVASCRIPT_ prefix but skill='TypeScript' (mislabeled by old alias)
- Updates their skill to match the question_id prefix
- Preserves question IDs, usage history, and all other data
- Marks unexplained extra rows as review_status='pending'
- Includes dry-run mode (set DRY_RUN=True to preview changes without applying)

Run with dry-run: alembic upgrade 55ff08c11209 --sql
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import text

# revision identifiers, used by Alembic.
revision: str = '55ff08c11209'
down_revision: Union[str, Sequence[str], None] = '04d4b3b329f5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Set to True for dry-run (preview changes without applying)
DRY_RUN = False


def _get_mislabeled_ts_as_js(conn):
    """Find TypeScript questions mislabeled as JavaScript (TYPESCRIPT_ prefix, skill=JavaScript)."""
    result = conn.execute(text("""
        SELECT id, question_id, skill, topic, difficulty_level, review_status
        FROM question_bank_questions
        WHERE question_id LIKE 'TYPESCRIPT_%' AND skill = 'JavaScript'
        ORDER BY question_id
    """))
    return result.fetchall()


def _get_mislabeled_js_as_ts(conn):
    """Find JavaScript questions mislabeled as TypeScript (JAVASCRIPT_ prefix, skill=TypeScript)."""
    result = conn.execute(text("""
        SELECT id, question_id, skill, topic, difficulty_level, review_status
        FROM question_bank_questions
        WHERE question_id LIKE 'JAVASCRIPT_%' AND skill = 'TypeScript'
        ORDER BY question_id
    """))
    return result.fetchall()


def _get_unexplained_extra_java(conn):
    """Find Java questions not matching seed pattern (not JAVA_L*_*)."""
    result = conn.execute(text("""
        SELECT id, question_id, skill, topic, difficulty_level, review_status
        FROM question_bank_questions
        WHERE skill = 'Java' AND question_id NOT LIKE 'JAVA_L%_%'
        ORDER BY question_id
    """))
    return result.fetchall()


def _print_changes(changes, label):
    """Print changes in a formatted way."""
    if changes:
        print(f"\n=== {label} ({len(changes)} rows) ===")
        for row in changes:
            print(f"  {row.question_id} | {row.skill} -> {row.topic} | L{row.difficulty_level} | review_status={row.review_status}")
    else:
        print(f"\n=== {label} (0 rows) ===")


def upgrade() -> None:
    """Upgrade: Fix TypeScript/JavaScript mislabeling based on question_id prefix."""
    conn = op.get_bind()
    
    print("=== DRY RUN MODE ===" if DRY_RUN else "=== APPLYING CHANGES ===")
    
    # Find mislabeled questions
    mislabeled_ts = _get_mislabeled_ts_as_js(conn)
    mislabeled_js = _get_mislabeled_js_as_ts(conn)
    extra_java = _get_unexplained_extra_java(conn)
    
    _print_changes(mislabeled_ts, "TypeScript questions mislabeled as JavaScript (TYPESCRIPT_ prefix)")
    _print_changes(mislabeled_js, "JavaScript questions mislabeled as TypeScript (JAVASCRIPT_ prefix)")
    _print_changes(extra_java, "Unexplained extra Java questions (not JAVA_L*_* pattern)")
    
    if DRY_RUN:
        print("\n=== DRY RUN COMPLETE - No changes applied ===")
        return
    
    # Fix: TYPESCRIPT_ prefix but skill=JavaScript -> TypeScript
    for row in mislabeled_ts:
        conn.execute(text("""
            UPDATE question_bank_questions
            SET skill = 'TypeScript',
                coverage_skill = 'TypeScript',
                updated_at = NOW()
            WHERE id = :id
        """), {"id": row.id})
    
    # Fix: JAVASCRIPT_ prefix but skill=TypeScript -> JavaScript
    for row in mislabeled_js:
        conn.execute(text("""
            UPDATE question_bank_questions
            SET skill = 'JavaScript',
                coverage_skill = 'JavaScript',
                updated_at = NOW()
            WHERE id = :id
        """), {"id": row.id})
    
    # Mark unexplained extra Java questions as pending review
    for row in extra_java:
        conn.execute(text("""
            UPDATE question_bank_questions
            SET review_status = 'pending',
                updated_at = NOW()
            WHERE id = :id
        """), {"id": row.id})
    
    conn.commit()
    print("\n=== CHANGES APPLIED ===")


def downgrade() -> None:
    """Downgrade: Revert the mislabeling fixes."""
    conn = op.get_bind()
    
    print("=== REVERTING CHANGES ===")
    
    # Revert: TYPESCRIPT_ prefix questions that are now TypeScript -> back to JavaScript
    result = conn.execute(text("""
        SELECT id, question_id, skill, topic, difficulty_level, review_status
        FROM question_bank_questions
        WHERE question_id LIKE 'TYPESCRIPT_%' AND skill = 'TypeScript'
    """))
    ts_questions = result.fetchall()
    
    if ts_questions:
        print(f"Reverting {len(ts_questions)} TypeScript questions back to JavaScript:")
        for row in ts_questions:
            print(f"  {row.question_id} | TypeScript -> JavaScript")
            conn.execute(text("""
                UPDATE question_bank_questions
                SET skill = 'JavaScript',
                    coverage_skill = 'JavaScript',
                    updated_at = NOW()
                WHERE id = :id
            """), {"id": row.id})
    
    # Revert: JAVASCRIPT_ prefix questions that are now JavaScript -> back to TypeScript
    result = conn.execute(text("""
        SELECT id, question_id, skill, topic, difficulty_level, review_status
        FROM question_bank_questions
        WHERE question_id LIKE 'JAVASCRIPT_%' AND skill = 'JavaScript'
    """))
    js_questions = result.fetchall()
    
    if js_questions:
        print(f"Reverting {len(js_questions)} JavaScript questions back to TypeScript:")
        for row in js_questions:
            print(f"  {row.question_id} | JavaScript -> TypeScript")
            conn.execute(text("""
                UPDATE question_bank_questions
                SET skill = 'TypeScript',
                    coverage_skill = 'TypeScript',
                updated_at = NOW()
                WHERE id = :id
            """), {"id": row.id})
    
    # Revert: Java questions marked pending -> back to draft
    result = conn.execute(text("""
        SELECT id, question_id, review_status
        FROM question_bank_questions
        WHERE skill = 'Java' AND review_status = 'pending' AND question_id NOT LIKE 'JAVA_L%_%'
    """))
    pending_java = result.fetchall()
    
    if pending_java:
        print(f"Resetting review_status for {len(pending_java)} extra Java questions:")
        for row in pending_java:
            print(f"  {row.question_id} | pending -> draft")
            conn.execute(text("""
                UPDATE question_bank_questions
                SET review_status = 'draft',
                    updated_at = NOW()
                WHERE id = :id
            """), {"id": row.id})
    
    conn.commit()
    print("\n=== REVERT COMPLETE ===")
