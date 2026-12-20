"""clean_qb_leftovers_in_session_state_qp

Revision ID: f3a2b8c9d4e1
Revises: be5c89613bda
Create Date: 2026-12-18

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect, text
import json


# revision identifiers, used by Alembic.
revision: str = 'f3a2b8c9d4e1'
down_revision: Union[str, Sequence[str], None] = 'be5c89613bda'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _clean_qb_from_question_plan(question_plan):
    """Replace QB: target_project with empty string in question_plan."""
    if not isinstance(question_plan, list):
        return question_plan
    cleaned = []
    for qp in question_plan:
        if isinstance(qp, dict) and 'target_project' in qp:
            tp = qp['target_project']
            if isinstance(tp, str) and tp.startswith('QB:'):
                qp = dict(qp)
                qp['target_project'] = ''
        cleaned.append(qp)
    return cleaned


def upgrade() -> None:
    """Upgrade: Clean QB: leftovers from question_plan target_project in session_state JSON."""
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
    
    print(f"Cleaned QB: leftovers from question_plan in {updated_count} sessions")


def downgrade() -> None:
    """Downgrade: Cannot restore original QB: values."""
    print("Downgrade: QB: cleanup cannot be reversed")
    pass