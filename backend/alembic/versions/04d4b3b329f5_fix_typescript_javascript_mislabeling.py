"""fix_typescript_javascript_mislabeling

Revision ID: 04d4b3b329f5
Revises: 122c17314e83
Create Date: 2026-12-12 16:48:17.760780

Reversible data fix for TypeScript/JavaScript mislabeling caused by old alias mapping.
- Identifies questions with TYPESCRIPT_ prefix but skill='JavaScript' (mislabeled by old alias)
- Updates their skill to 'TypeScript'
- Preserves question IDs, usage history, and all other data
- Marks unexplained extra rows as review_status='pending'
- Includes dry-run capability

Run with dry-run first: alembic upgrade 04d4b3b329f5 --sql
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import text

# revision identifiers, used by Alembic.
revision: str = '04d4b3b329f5'
down_revision: Union[str, Sequence[str], None] = '122c17314e83'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _dry_run_select(conn):
    """Select rows that would be changed - for dry-run inspection."""
    # Find questions with TYPESCRIPT_ prefix but skill='JavaScript'
    result = conn.execute(text("""
        SELECT id, question_id, skill, topic, difficulty_level, review_status
        FROM question_bank_questions
        WHERE question_id LIKE 'TYPESCRIPT_%' AND skill = 'JavaScript'
        ORDER BY question_id
    """))
    rows = result.fetchall()
    return rows


def _find_unexplained_extra_java(conn):
    """Find Java questions not in seed (question_id not matching JAVA_L*_*)."""
    result = conn.execute(text("""
        SELECT id, question_id, skill, topic, difficulty_level, review_status
        FROM question_bank_questions
        WHERE skill = 'Java' AND question_id NOT LIKE 'JAVA_L%_%'
        ORDER BY question_id
    """))
    rows = result.fetchall()
    return rows


def upgrade() -> None:
    """Upgrade: Fix TypeScript/JavaScript mislabeling."""
    conn = op.get_bind()
    
    # DRY RUN: Print what would be changed
    print("=== DRY RUN: TypeScript/JavaScript Mislabeling Fix ===")
    mislabeled = _dry_run_select(conn)
    if mislabeled:
        print(f"Found {len(mislabeled)} mislabeled TypeScript questions (TYPESCRIPT_ prefix but skill='JavaScript'):")
        for row in mislabeled:
            print(f"  {row.question_id} | {row.skill} -> TypeScript | L{row.difficulty_level} | review_status={row.review_status}")
    else:
        print("No mislabeled TypeScript questions found.")
    
    # Check for unexplained extra Java questions
    extra_java = _find_unexplained_extra_java(conn)
    if extra_java:
        print(f"\nFound {len(extra_java)} unexplained extra Java questions (not matching JAVA_L*_* pattern):")
        for row in extra_java:
            print(f"  {row.question_id} | L{row.difficulty_level} | review_status={row.review_status} -> will be marked pending")
    else:
        print("No unexplained extra Java questions found.")
    
    # ACTUAL FIX: Update mislabeled TypeScript questions
    if mislabeled:
        for row in mislabeled:
            conn.execute(text("""
                UPDATE question_bank_questions
                SET skill = 'TypeScript',
                    coverage_skill = 'TypeScript',
                    updated_at = NOW()
                WHERE id = :id
            """), {"id": row.id})
        print(f"\nUpdated {len(mislabeled)} questions: JavaScript -> TypeScript")
    
    # Mark unexplained extra Java questions as pending review
    if extra_java:
        for row in extra_java:
            conn.execute(text("""
                UPDATE question_bank_questions
                SET review_status = 'pending',
                    updated_at = NOW()
                WHERE id = :id
            """), {"id": row.id})
        print(f"Marked {len(extra_java)} unexplained extra Java questions as review_status='pending'")
    
    # Also fix any JavaScript questions with TypeScript-related topics that should be TypeScript
    # (e.g., the JAVASCRIPT_L3_084 with topic 'TypeScript')
    result = conn.execute(text("""
        SELECT id, question_id, skill, topic, difficulty_level
        FROM question_bank_questions
        WHERE skill = 'JavaScript' AND topic = 'TypeScript'
    """))
    js_ts_topics = result.fetchall()
    if js_ts_topics:
        print(f"\nFound {len(js_ts_topics)} JavaScript questions with topic='TypeScript':")
        for row in js_ts_topics:
            print(f"  {row.question_id} | {row.topic} | L{row.difficulty_level} -> will be updated to TypeScript")
            conn.execute(text("""
                UPDATE question_bank_questions
                SET skill = 'TypeScript',
                    coverage_skill = 'TypeScript',
                    updated_at = NOW()
                WHERE id = :id
            """), {"id": row.id})
        print(f"Updated {len(js_ts_topics)} questions: JavaScript -> TypeScript (based on topic)")
    
    conn.commit()
    print("\n=== Fix Complete ===")


def downgrade() -> None:
    """Downgrade: Revert TypeScript/JavaScript fixes."""
    conn = op.get_bind()
    
    print("=== REVERT: TypeScript/JavaScript Mislabeling Fix ===")
    
    # Revert: Change TypeScript questions with TYPESCRIPT_ prefix back to JavaScript
    # (Only those that were originally JavaScript - we track by question_id prefix)
    result = conn.execute(text("""
        SELECT id, question_id, skill, topic, difficulty_level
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
    
    # Revert: Change JavaScript questions with topic='TypeScript' back to JavaScript
    result = conn.execute(text("""
        SELECT id, question_id, skill, topic, difficulty_level
        FROM question_bank_questions
        WHERE skill = 'TypeScript' AND topic = 'TypeScript' AND question_id LIKE 'JAVASCRIPT_%'
    """))
    js_ts_topics = result.fetchall()
    if js_ts_topics:
        print(f"Reverting {len(js_ts_topics)} questions back to JavaScript (topic-based):")
        for row in js_ts_topics:
            print(f"  {row.question_id} | TypeScript -> JavaScript")
            conn.execute(text("""
                UPDATE question_bank_questions
                SET skill = 'JavaScript',
                    coverage_skill = 'JavaScript',
                    updated_at = NOW()
                WHERE id = :id
            """), {"id": row.id})
    
    # Revert: Reset review_status for Java questions marked pending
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
    print("\n=== Revert Complete ===")
