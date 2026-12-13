"""Add Project model with P1/P2/P3 identifiers

Revision ID: 1e53c0a58334
Revises: a1b2c3d4e5f6
Create Date: 2026-12-02 22:42:43.653475

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = '1e53c0a58334'
down_revision: Union[str, Sequence[str], None] = 'a1b2c3d4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(table_name: str) -> bool:
    """Check if a table exists."""
    conn = op.get_bind()
    inspector = inspect(conn)
    return table_name in inspector.get_table_names()


def _has_column(table_name: str, column_name: str) -> bool:
    """Check if a column exists in a table."""
    conn = op.get_bind()
    inspector = inspect(conn)
    columns = [col['name'] for col in inspector.get_columns(table_name)]
    return column_name in columns


def _has_index(table_name: str, index_name: str) -> bool:
    """Check if an index exists on a table."""
    conn = op.get_bind()
    inspector = inspect(conn)
    indexes = [idx['name'] for idx in inspector.get_indexes(table_name)]
    return index_name in indexes


def _get_column_type(table_name: str, column_name: str):
    """Get the type of a column."""
    conn = op.get_bind()
    inspector = inspect(conn)
    columns = inspector.get_columns(table_name)
    for col in columns:
        if col['name'] == column_name:
            return col['type']
    return None


def upgrade() -> None:
    """Upgrade schema."""
    # Create projects table if it doesn't exist
    if not _has_table('projects'):
        op.create_table('projects',
            sa.Column('id', sa.UUID(), nullable=False),
            sa.Column('resume_id', sa.UUID(), nullable=False),
            sa.Column('project_identifier', sa.String(length=10), nullable=False),
            sa.Column('name', sa.String(length=150), nullable=False),
            sa.Column('raw_description', sa.Text(), nullable=True),
            sa.Column('structured_summary', sa.Text(), nullable=True),
            sa.Column('technical_components', sa.JSON(), nullable=True),
            sa.Column('technologies', sa.JSON(), nullable=True),
            sa.Column('claims', sa.JSON(), nullable=True),
            sa.Column('evidence_texts', sa.JSON(), nullable=True),
            sa.Column('unknown_details', sa.JSON(), nullable=True),
            sa.Column('questions_asked', sa.Integer(), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
            sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
            sa.ForeignKeyConstraint(['resume_id'], ['resumes.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id')
        )
    
    # Create indexes for projects table
    if not _has_index('projects', 'idx_projects_identifier'):
        op.create_index('idx_projects_identifier', 'projects', ['resume_id', 'project_identifier'], unique=False)
    if not _has_index('projects', 'idx_projects_resume'):
        op.create_index('idx_projects_resume', 'projects', ['resume_id'], unique=False)
    if not _has_index('projects', 'ix_projects_id'):
        op.create_index(op.f('ix_projects_id'), 'projects', ['id'], unique=False)
    if not _has_index('projects', 'ix_projects_project_identifier'):
        op.create_index(op.f('ix_projects_project_identifier'), 'projects', ['project_identifier'], unique=False)
    if not _has_index('projects', 'ix_projects_resume_id'):
        op.create_index(op.f('ix_projects_resume_id'), 'projects', ['resume_id'], unique=False)

    # Alter interview_questions columns if needed
    # Note: alter_column with type changes can be tricky, so we check if the column exists first
    if _has_column('interview_questions', 'category'):
        # Check if type needs to be changed from VARCHAR(50) to String(100)
        # In PostgreSQL, VARCHAR(50) and VARCHAR(100) are compatible for ALTER TYPE
        op.alter_column('interview_questions', 'category',
                   existing_type=sa.VARCHAR(length=50),
                   type_=sa.String(length=100),
                   existing_nullable=False)
    
    if _has_column('interview_questions', 'targeted_claim'):
        op.alter_column('interview_questions', 'targeted_claim',
                   existing_type=sa.TEXT(),
                   nullable=True)
    
    if _has_column('interview_questions', 'evidence_ids'):
        op.alter_column('interview_questions', 'evidence_ids',
                   existing_type=postgresql.JSON(astext_type=sa.Text()),
                   nullable=False,
                   existing_server_default=sa.text("'[]'::json"))
    
    if _has_column('interview_questions', 'evidence_text'):
        op.alter_column('interview_questions', 'evidence_text',
                   existing_type=sa.TEXT(),
                   nullable=False,
                   existing_server_default=sa.text("''::text"))
    
    if _has_column('interview_questions', 'rationale'):
        op.alter_column('interview_questions', 'rationale',
                   existing_type=sa.TEXT(),
                   nullable=False,
                   existing_server_default=sa.text("''::text"))
    
    if _has_column('interview_questions', 'grounding_score'):
        op.alter_column('interview_questions', 'grounding_score',
                   existing_type=sa.DOUBLE_PRECISION(precision=53),
                   nullable=False,
                   existing_server_default=sa.text('1.0'))
    
    if _has_column('interview_questions', 'relevance_score'):
        op.alter_column('interview_questions', 'relevance_score',
                   existing_type=sa.DOUBLE_PRECISION(precision=53),
                   nullable=False,
                   existing_server_default=sa.text('1.0'))
    
    if _has_column('interview_questions', 'technical_quality_score'):
        op.alter_column('interview_questions', 'technical_quality_score',
                   existing_type=sa.DOUBLE_PRECISION(precision=53),
                   nullable=False,
                   existing_server_default=sa.text('1.0'))

    # Create indexes for interview_questions
    if not _has_index('interview_questions', 'idx_questions_category'):
        op.create_index('idx_questions_category', 'interview_questions', ['category'], unique=False)
    if not _has_index('interview_questions', 'idx_questions_difficulty'):
        op.create_index('idx_questions_difficulty', 'interview_questions', ['difficulty'], unique=False)
    if not _has_index('interview_questions', 'idx_questions_resume'):
        op.create_index('idx_questions_resume', 'interview_questions', ['resume_id'], unique=False)
    if not _has_index('interview_questions', 'ix_interview_questions_retrieval_trace_id'):
        op.create_index(op.f('ix_interview_questions_retrieval_trace_id'), 'interview_questions', ['retrieval_trace_id'], unique=False)

    # Alter relationships columns
    if _has_column('relationships', 'section'):
        op.alter_column('relationships', 'section',
                   existing_type=sa.VARCHAR(length=100),
                   nullable=False,
                   existing_server_default=sa.text("'General'::character varying"))
    
    if _has_column('relationships', 'evidence_text'):
        op.alter_column('relationships', 'evidence_text',
                   existing_type=sa.TEXT(),
                   nullable=False,
                   existing_server_default=sa.text("''::text"))
    
    if _has_column('relationships', 'confidence'):
        op.alter_column('relationships', 'confidence',
                   existing_type=sa.DOUBLE_PRECISION(precision=53),
                   nullable=False)
    
    if _has_column('relationships', 'extraction_method'):
        op.alter_column('relationships', 'extraction_method',
                   existing_type=sa.VARCHAR(length=50),
                   nullable=False,
                   existing_server_default=sa.text("'dependency_parsed'::character varying"))
    
    if _has_column('relationships', 'created_at'):
        op.alter_column('relationships', 'created_at',
                   existing_type=postgresql.TIMESTAMP(),
                   nullable=False,
                   existing_server_default=sa.text('now()'))

    # Drop and recreate index for relationships
    if _has_index('relationships', 'ix_relationships_resume_id'):
        op.drop_index(op.f('ix_relationships_resume_id'), table_name='relationships')
    if not _has_index('relationships', 'ix_relationships_id'):
        op.create_index(op.f('ix_relationships_id'), 'relationships', ['id'], unique=False)

    # Alter resumes.created_at
    if _has_column('resumes', 'created_at'):
        op.alter_column('resumes', 'created_at',
                   existing_type=postgresql.TIMESTAMP(),
                   type_=sa.DateTime(timezone=True),
                   nullable=True)

    # Create index for resumes
    if not _has_index('resumes', 'ix_resumes_id'):
        op.create_index(op.f('ix_resumes_id'), 'resumes', ['id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    # Drop index for resumes
    if _has_index('resumes', 'ix_resumes_id'):
        op.drop_index(op.f('ix_resumes_id'), table_name='resumes')
    
    # Revert resumes.created_at
    if _has_column('resumes', 'created_at'):
        op.alter_column('resumes', 'created_at',
                   existing_type=sa.DateTime(timezone=True),
                   type_=postgresql.TIMESTAMP(),
                   nullable=False)
    
    # Recreate index for relationships
    if _has_index('relationships', 'ix_relationships_id'):
        op.drop_index(op.f('ix_relationships_id'), table_name='relationships')
    if not _has_index('relationships', 'ix_relationships_resume_id'):
        op.create_index(op.f('ix_relationships_resume_id'), 'relationships', ['resume_id'], unique=False)
    
    # Revert relationships columns
    if _has_column('relationships', 'created_at'):
        op.alter_column('relationships', 'created_at',
                   existing_type=postgresql.TIMESTAMP(),
                   nullable=True,
                   existing_server_default=sa.text('now()'))
    
    if _has_column('relationships', 'extraction_method'):
        op.alter_column('relationships', 'extraction_method',
                   existing_type=sa.VARCHAR(length=50),
                   nullable=True,
                   existing_server_default=sa.text("'dependency_parsed'::character varying"))
    
    if _has_column('relationships', 'confidence'):
        op.alter_column('relationships', 'confidence',
                   existing_type=sa.DOUBLE_PRECISION(precision=53),
                   nullable=True)
    
    if _has_column('relationships', 'evidence_text'):
        op.alter_column('relationships', 'evidence_text',
                   existing_type=sa.TEXT(),
                   nullable=True,
                   existing_server_default=sa.text("''::text"))
    
    if _has_column('relationships', 'section'):
        op.alter_column('relationships', 'section',
                   existing_type=sa.VARCHAR(length=100),
                   nullable=True,
                   existing_server_default=sa.text("'General'::character varying"))
    
    # Drop indexes for interview_questions
    if _has_index('interview_questions', 'ix_interview_questions_retrieval_trace_id'):
        op.drop_index(op.f('ix_interview_questions_retrieval_trace_id'), table_name='interview_questions')
    if _has_index('interview_questions', 'idx_questions_resume'):
        op.drop_index('idx_questions_resume', table_name='interview_questions')
    if _has_index('interview_questions', 'idx_questions_difficulty'):
        op.drop_index('idx_questions_difficulty', table_name='interview_questions')
    if _has_index('interview_questions', 'idx_questions_category'):
        op.drop_index('idx_questions_category', table_name='interview_questions')
    
    # Revert interview_questions columns
    if _has_column('interview_questions', 'technical_quality_score'):
        op.alter_column('interview_questions', 'technical_quality_score',
                   existing_type=sa.DOUBLE_PRECISION(precision=53),
                   nullable=True,
                   existing_server_default=sa.text('1.0'))
    
    if _has_column('interview_questions', 'relevance_score'):
        op.alter_column('interview_questions', 'relevance_score',
                   existing_type=sa.DOUBLE_PRECISION(precision=53),
                   nullable=True,
                   existing_server_default=sa.text('1.0'))
    
    if _has_column('interview_questions', 'grounding_score'):
        op.alter_column('interview_questions', 'grounding_score',
                   existing_type=sa.DOUBLE_PRECISION(precision=53),
                   nullable=True,
                   existing_server_default=sa.text('1.0'))
    
    if _has_column('interview_questions', 'rationale'):
        op.alter_column('interview_questions', 'rationale',
                   existing_type=sa.TEXT(),
                   nullable=True,
                   existing_server_default=sa.text("''::text"))
    
    if _has_column('interview_questions', 'evidence_text'):
        op.alter_column('interview_questions', 'evidence_text',
                   existing_type=sa.TEXT(),
                   nullable=True,
                   existing_server_default=sa.text("''::text"))
    
    if _has_column('interview_questions', 'evidence_ids'):
        op.alter_column('interview_questions', 'evidence_ids',
                   existing_type=postgresql.JSON(astext_type=sa.Text()),
                   nullable=True,
                   existing_server_default=sa.text("'[]'::json"))
    
    if _has_column('interview_questions', 'targeted_claim'):
        op.alter_column('interview_questions', 'targeted_claim',
                   existing_type=sa.TEXT(),
                   nullable=False)
    
    if _has_column('interview_questions', 'category'):
        op.alter_column('interview_questions', 'category',
                   existing_type=sa.String(length=100),
                   type_=sa.VARCHAR(length=50),
                   existing_nullable=False)
    
    # Drop indexes for projects
    if _has_index('projects', 'ix_projects_resume_id'):
        op.drop_index(op.f('ix_projects_resume_id'), table_name='projects')
    if _has_index('projects', 'ix_projects_project_identifier'):
        op.drop_index(op.f('ix_projects_project_identifier'), table_name='projects')
    if _has_index('projects', 'ix_projects_id'):
        op.drop_index(op.f('ix_projects_id'), table_name='projects')
    if _has_index('projects', 'idx_projects_resume'):
        op.drop_index('idx_projects_resume', table_name='projects')
    if _has_index('projects', 'idx_projects_identifier'):
        op.drop_index('idx_projects_identifier', table_name='projects')
    
    # Drop projects table
    if _has_table('projects'):
        op.drop_table('projects')
