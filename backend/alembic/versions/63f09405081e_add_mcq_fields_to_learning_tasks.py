"""add_mcq_fields_to_learning_tasks

Revision ID: 63f09405081e
Revises: f9b0c1d2e3f4
Create Date: 2026-12-23 00:34:43.262384

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '63f09405081e'
down_revision: Union[str, Sequence[str], None] = 'f9b0c1d2e3f4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema - add MCQ fields to daily_learning_tasks and learning_task_attempts."""
    # Add new columns to daily_learning_tasks
    op.add_column('daily_learning_tasks', sa.Column('teaching_paragraph_1', sa.Text(), nullable=False, server_default=''))
    op.add_column('daily_learning_tasks', sa.Column('teaching_paragraph_2', sa.Text(), nullable=False, server_default=''))
    op.add_column('daily_learning_tasks', sa.Column('mcq_questions', sa.JSON(), nullable=False, server_default='[]'))

    # Remove old columns
    op.drop_column('daily_learning_tasks', 'concept_brief')
    op.drop_column('daily_learning_tasks', 'prompt_text')

    # Add mcq_answers to learning_task_attempts
    op.add_column('learning_task_attempts', sa.Column('mcq_answers', sa.JSON(), nullable=True))


def downgrade() -> None:
    """Downgrade schema - remove MCQ fields."""
    op.drop_column('learning_task_attempts', 'mcq_answers')

    op.add_column('daily_learning_tasks', sa.Column('prompt_text', sa.Text(), nullable=False, server_default=''))
    op.add_column('daily_learning_tasks', sa.Column('concept_brief', sa.Text(), nullable=False, server_default=''))
    op.drop_column('daily_learning_tasks', 'mcq_questions')
    op.drop_column('daily_learning_tasks', 'teaching_paragraph_2')
    op.drop_column('daily_learning_tasks', 'teaching_paragraph_1')