"""add_interview_question_p2_columns

Revision ID: 5b69cb740ee0
Revises: c36c2aeb2def
Create Date: 2026-12-17

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = '5b69cb740ee0'
down_revision: Union[str, Sequence[str], None] = 'c36c2aeb2def'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(table_name: str) -> bool:
    conn = op.get_bind()
    inspector = inspect(conn)
    return table_name in inspector.get_table_names()


def _has_column(table_name: str, column_name: str) -> bool:
    conn = op.get_bind()
    inspector = inspect(conn)
    columns = [col['name'] for col in inspector.get_columns(table_name)]
    return column_name in columns


def _has_index(table_name: str, index_name: str) -> bool:
    conn = op.get_bind()
    inspector = inspect(conn)
    indexes = [idx['name'] for idx in inspector.get_indexes(table_name)]
    return index_name in indexes


def upgrade() -> None:
    """Upgrade schema."""
    if not _has_table('interview_questions'):
        return

    # Add new columns
    if not _has_column('interview_questions', 'slot_type'):
        op.add_column('interview_questions', sa.Column('slot_type', sa.String(20), nullable=True, server_default='skills'))
    
    if not _has_column('interview_questions', 'served_at'):
        op.add_column('interview_questions', sa.Column('served_at', sa.DateTime(timezone=True), nullable=True))
    
    if not _has_column('interview_questions', 'source'):
        op.add_column('interview_questions', sa.Column('source', sa.String(20), nullable=True, server_default='bank'))
    
    if not _has_column('interview_questions', 'source_question_id'):
        op.add_column('interview_questions', sa.Column('source_question_id', UUID(as_uuid=True), nullable=True))
    
    if not _has_column('interview_questions', 'version'):
        op.add_column('interview_questions', sa.Column('version', sa.Integer(), nullable=False, server_default='1'))
    
    # Create unique indexes
    conn = op.get_bind()
    inspector = inspect(conn)
    
    # Unique index on (session_id, slot_position)
    if not _has_index('interview_questions', 'uq_interview_questions_session_slot'):
        op.create_unique_constraint(
            'uq_interview_questions_session_slot',
            'interview_questions',
            ['session_id', 'slot_position']
        )
    
    # Unique index on (session_id, source_question_id) where source_question_id is not null
    # PostgreSQL partial unique index
    if not _has_index('interview_questions', 'uq_interview_questions_session_source_qid'):
        op.execute(sa.text("""
            CREATE UNIQUE INDEX uq_interview_questions_session_source_qid 
            ON interview_questions (session_id, source_question_id) 
            WHERE source_question_id IS NOT NULL
        """))
    
    # Migrate existing QB: rows in target_project to source_question_id
    # and clear target_project for bank questions
    op.execute(sa.text(
        "UPDATE interview_questions "
        "SET source_question_id = REPLACE(target_project, 'QB:', '')::uuid, "
        "    source = 'bank', "
        "    target_project = NULL "
        "WHERE target_project LIKE 'QB:%' "
        "AND source_question_id IS NULL"
    ))
    
    # Update slot_type based on question_type
    op.execute(sa.text(
        "UPDATE interview_questions "
        "SET slot_type = question_type "
        "WHERE slot_type IS NULL"
    ))
    
    # Set served_at for READY questions that have text
    op.execute(sa.text(
        "UPDATE interview_questions "
        "SET served_at = created_at "
        "WHERE slot_status = 'READY' AND served_at IS NULL AND question_text IS NOT NULL"
    ))
    
    # Set version to 1 for all existing rows
    op.execute(sa.text(
        "UPDATE interview_questions "
        "SET version = 1 "
        "WHERE version IS NULL"
    ))


def downgrade() -> None:
    """Downgrade schema."""
    if not _has_table('interview_questions'):
        return

    conn = op.get_bind()
    inspector = inspect(conn)
    
    # Drop unique constraints/indexes
    if _has_index('interview_questions', 'uq_interview_questions_session_source_qid'):
        op.execute(sa.text("DROP INDEX IF EXISTS uq_interview_questions_session_source_qid"))
    
    if _has_index('interview_questions', 'uq_interview_questions_session_slot'):
        op.drop_constraint('uq_interview_questions_session_slot', 'interview_questions', type_='unique')
    
    # Drop columns
    columns_to_drop = ['version', 'source_question_id', 'source', 'served_at', 'slot_type']
    for col in columns_to_drop:
        if _has_column('interview_questions', col):
            op.drop_column('interview_questions', col)