"""add_slot_status_to_interview_questions

Revision ID: d510b98c38cc
Revises: a74a40c9bd7e
Create Date: 2026-12-15 01:46:18.502802

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd510b98c38cc'
down_revision: Union[str, Sequence[str], None] = 'a74a40c9bd7e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'interview_questions',
        sa.Column('slot_status', sa.String(20), nullable=False, server_default='PENDING')
    )
    op.add_column(
        'interview_questions',
        sa.Column('slot_position', sa.Integer(), nullable=True)
    )
    op.add_column(
        'interview_questions',
        sa.Column('generation_error', sa.Text(), nullable=True)
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('interview_questions', 'generation_error')
    op.drop_column('interview_questions', 'slot_position')
    op.drop_column('interview_questions', 'slot_status')
