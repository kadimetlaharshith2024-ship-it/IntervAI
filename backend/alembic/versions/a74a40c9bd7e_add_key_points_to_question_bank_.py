"""add_key_points_to_question_bank_questions

Revision ID: a74a40c9bd7e
Revises: 878dbc538826
Create Date: 2026-12-15 01:43:42.641157

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a74a40c9bd7e'
down_revision: Union[str, Sequence[str], None] = '878dbc538826'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'question_bank_questions',
        sa.Column('key_points', sa.ARRAY(sa.Text()), nullable=False, server_default='{}')
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('question_bank_questions', 'key_points')
