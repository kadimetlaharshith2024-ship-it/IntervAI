"""clean_qb_leftovers_in_session_state

Revision ID: be5c89613bda
Revises: 5b69cb740ee0
Create Date: 2026-12-18

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect, text
import json


# revision identifiers, used by Alembic.
revision: str = 'be5c89613bda'
down_revision: Union[str, Sequence[str], None] = '5b69cb740ee0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _clean_qb_from_tested_projects(projects_list):
    """Remove QB: entries from tested_projects list."""
    if not isinstance(projects_list, list):
        return projects_list
    cleaned = [p for p in projects_list if not (isinstance(p, str) and p.startswith('QB:'))]
    return cleaned


def _clean_qb_from_question_plan(question_plan):
    """Replace QB: target_project with project name or empty string in question_plan."""
    if not isinstance(question_plan, list):
        return question_plan
    cleaned = []
    for qp in question_plan:
        if isinstance(qp, dict) and 'target_project' in qp:
            tp = qp['target_project']
            if isinstance(tp, str) and tp.startswith('QB:'):
                # Replace with empty string - the project name will be resolved from the interview_questions table
                qp = dict(qp)
                qp['target_project'] = ''
        cleaned.append(qp)
    return cleaned


def upgrade() -> None:
    """Upgrade: Clean QB: leftovers from session_state JSON."""
    conn = op.get_bind()
    
    # Get all sessions with QB: in session_state
    result = conn.execute(text("""
        SELECT id, session_state 
        FROM interview_sessions 
        WHERE session_state::text LIKE '%QB:%'
    """))
    
    updated_count = 0
    for row in result:
        session_id = row.id
        state = row.session_state
        if not state:
            continue
        
        modified = False
        
        # Clean tested_projects
        if 'tested_projects' in state:
            original = state['tested_projects']
            cleaned = _clean_qb_from_tested_projects(original)
            if cleaned != original:
                state['tested_projects'] = cleaned
                modified = True
        
        # Clean question_plan target_project
        if 'question_plan' in state:
            original = state['question_plan']
            cleaned = _clean_qb_from_question_plan(original)
            if cleaned != original:
                state['question_plan'] = cleaned
                modified = True
        
        if modified:
            import json
            conn.execute(text("""
                UPDATE interview_sessions 
                SET session_state = :state 
                WHERE id = :id
            """), {'state': json.dumps(state), 'id': session_id})
            updated_count += 1
    
    print(f"Cleaned QB: leftovers from {updated_count} sessions")


def downgrade() -> None:
    """Downgrade: Cannot restore original QB: values as they were already migrated to interview_questions.source_question_id.
    This is a data cleaning operation that cannot be fully reversed."""
    print("Downgrade: QB: cleanup cannot be reversed as original values were already migrated to interview_questions.source_question_id")
    pass