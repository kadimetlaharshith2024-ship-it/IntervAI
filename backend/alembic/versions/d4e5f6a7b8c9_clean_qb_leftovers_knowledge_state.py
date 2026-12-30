"""clean_qb_leftovers_in_knowledge_state

Revision ID: d4e5f6a7b8c9
Revises: f3a2b8c9d4e1
Create Date: 2026-12-18

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect, text
import json


# revision identifiers, used by Alembic.
revision: str = 'd4e5f6a7b8c9'
down_revision: Union[str, Sequence[str], None] = 'f3a2b8c9d4e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _clean_qb_from_knowledge_state(state):
    """Remove QB: entries from knowledge_state.projects[*].project_name."""
    if not isinstance(state, dict):
        return state, False
    
    modified = False
    if 'knowledge_state' in state and isinstance(state['knowledge_state'], dict):
        ks = state['knowledge_state']
        if 'projects' in ks and isinstance(ks['projects'], dict):
            for proj_key, proj_data in ks['projects'].items():
                if isinstance(proj_data, dict) and 'project_name' in proj_data:
                    pn = proj_data['project_name']
                    if isinstance(pn, str) and pn.startswith('QB:'):
                        proj_data['project_name'] = ''
                        modified = True
    return state, modified


def upgrade() -> None:
    """Upgrade: Clean QB: leftovers from knowledge_state.projects[*].project_name."""
    conn = op.get_bind()
    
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
        
        cleaned_state, modified = _clean_qb_from_knowledge_state(state)
        
        if modified:
            import json
            conn.execute(text("""
                UPDATE interview_sessions 
                SET session_state = :state 
                WHERE id = :id
            """), {'state': json.dumps(state), 'id': session_id})
            updated_count += 1
    
    print(f"Cleaned QB: leftovers from knowledge_state in {updated_count} sessions")


def downgrade() -> None:
    """Downgrade: Cannot restore original QB: values."""
    print("Downgrade: QB: cleanup cannot be reversed")
    pass