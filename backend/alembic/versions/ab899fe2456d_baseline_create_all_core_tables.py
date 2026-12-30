"""baseline_create_all_core_tables

Revision ID: ab899fe2456d
Revises: 
Create Date: 2026-12-13 08:42:50.427311

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID, JSONB, ENUM


# revision identifiers, used by Alembic.
revision: str = 'ab899fe2456d'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: Create all core tables from models with correct naming convention."""
    # Create review_status_enum type first
    op.execute("CREATE TYPE review_status_enum AS ENUM ('draft', 'reviewed', 'approved', 'deprecated', 'pending')")

    # 1. users table
    op.create_table(
        'users',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('email', sa.String(length=255), nullable=False, unique=True),
        sa.Column('password_hash', sa.String(length=255), nullable=False),
        sa.Column('full_name', sa.String(length=255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    )
    # unique index on email created by unique=True, index on id by primary_key

    # 2. skills table
    op.create_table(
        'skills',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('name', sa.String(length=100), nullable=False, unique=True),
        sa.Column('category', sa.String(length=50), nullable=True),
    )
    # unique index on name created by unique=True, index on id by primary_key

    # 3. resumes table
    op.create_table(
        'resumes',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('filename', sa.String(length=255), nullable=False),
        sa.Column('raw_text', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('user_id', UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True),
    )
    # index on user_id created by index=True in column, index on id by primary_key

    # 4. projects table
    op.create_table(
        'projects',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('resume_id', UUID(as_uuid=True), sa.ForeignKey('resumes.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('project_identifier', sa.String(length=10), nullable=False),
        sa.Column('name', sa.String(length=150), nullable=False),
        sa.Column('raw_description', sa.Text(), nullable=True),
        sa.Column('structured_summary', sa.Text(), nullable=True),
        sa.Column('technical_components', sa.JSON(), nullable=True, default=list),
        sa.Column('technologies', sa.JSON(), nullable=True, default=list),
        sa.Column('claims', sa.JSON(), nullable=True, default=list),
        sa.Column('evidence_texts', sa.JSON(), nullable=True, default=list),
        sa.Column('unknown_details', sa.JSON(), nullable=True, default=list),
        sa.Column('questions_asked', sa.Integer(), nullable=False, default=0),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), onupdate=sa.text('now()'), server_default=sa.text('now()'), nullable=True),
    )
    # index on resume_id created by index=True in column, index on id by primary_key
    op.create_index('idx_projects_identifier', 'projects', ['resume_id', 'project_identifier'], unique=False)

    # 5. relationships table
    op.create_table(
        'relationships',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('resume_id', UUID(as_uuid=True), sa.ForeignKey('resumes.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('source_entity', sa.Text(), nullable=False),
        sa.Column('relation_type', sa.String(length=100), nullable=False),
        sa.Column('target_entity', sa.Text(), nullable=False),
        sa.Column('section', sa.String(length=100), nullable=False, default='General'),
        sa.Column('evidence_text', sa.Text(), nullable=False),
        sa.Column('confidence', sa.Float(), nullable=False, default=1.0),
        sa.Column('context_entity', sa.String(length=150), nullable=True),
        sa.Column('extraction_method', sa.String(length=50), nullable=False, default='dependency_parsed'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    )
    # index on resume_id created by index=True in column, index on id by primary_key
    op.create_index('idx_relationships_method', 'relationships', ['extraction_method'], unique=False)
    op.create_index('idx_relationships_section', 'relationships', ['section'], unique=False)

    # 6. resume_chunks table
    op.create_table(
        'resume_chunks',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('resume_id', UUID(as_uuid=True), sa.ForeignKey('resumes.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('chunk_id', sa.String(length=100), nullable=False, unique=True),
        sa.Column('section', sa.String(length=100), nullable=False),
        sa.Column('project', sa.String(length=150), nullable=True),
        sa.Column('chunk_text', sa.Text(), nullable=False),
        sa.Column('embedding', sa.JSON(), nullable=True),
        sa.Column('embedding_model', sa.String(length=100), nullable=False),
        sa.Column('embedding_version', sa.String(length=50), nullable=False, default='1.0'),
        sa.Column('char_start', sa.Integer(), nullable=True),
        sa.Column('char_end', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    )
    # index on resume_id created by index=True, unique on chunk_id by unique=True, index on id by primary_key
    op.create_index('idx_chunks_project', 'resume_chunks', ['project'], unique=False)
    op.create_index('idx_chunks_section', 'resume_chunks', ['section'], unique=False)

    # 7. resume_claims table
    op.create_table(
        'resume_claims',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('resume_id', UUID(as_uuid=True), sa.ForeignKey('resumes.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('claim_id', sa.String(length=100), nullable=False, unique=True),
        sa.Column('claim_text', sa.Text(), nullable=False),
        sa.Column('section', sa.String(length=100), nullable=False),
        sa.Column('project', sa.String(length=150), nullable=True),
        sa.Column('target_entity', sa.String(length=150), nullable=True),
        sa.Column('relation_type', sa.String(length=100), nullable=True),
        sa.Column('evidence_text', sa.Text(), nullable=False),
        sa.Column('confidence', sa.Float(), nullable=False, default=1.0),
        sa.Column('status', sa.String(length=50), nullable=False, default='UNTESTED'),
        sa.Column('provenance', sa.String(length=100), nullable=False, default='relationship_extraction'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    )
    # index on resume_id created by index=True, unique on claim_id by unique=True, index on id by primary_key
    op.create_index('idx_claims_project', 'resume_claims', ['project'], unique=False)
    op.create_index('idx_claims_status', 'resume_claims', ['status'], unique=False)

    # 8. resume_skills table (composite primary key)
    op.create_table(
        'resume_skills',
        sa.Column('resume_id', UUID(as_uuid=True), sa.ForeignKey('resumes.id', ondelete='CASCADE'), primary_key=True, nullable=False),
        sa.Column('skill_id', sa.Integer(), sa.ForeignKey('skills.id', ondelete='CASCADE'), primary_key=True, nullable=False),
        sa.Column('extraction_confidence', sa.Float(), nullable=False, default=1.0),
    )

    # 9. retrieval_traces table
    op.create_table(
        'retrieval_traces',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('trace_id', sa.String(length=100), nullable=False, unique=True),
        sa.Column('request_id', sa.String(length=100), nullable=False),
        sa.Column('resume_id', UUID(as_uuid=True), sa.ForeignKey('resumes.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('query_intent', sa.Text(), nullable=False),
        sa.Column('retrieval_config', sa.JSON(), nullable=False),
        sa.Column('retrieval_scores', sa.JSON(), nullable=False),
        sa.Column('selected_evidence', sa.JSON(), nullable=False),
        sa.Column('discarded_evidence', sa.JSON(), nullable=True),
        sa.Column('final_context', sa.JSON(), nullable=False),
        sa.Column('latencies_ms', sa.JSON(), nullable=False),
        sa.Column('validation_result', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    )
    # index on resume_id created by index=True, unique on trace_id by unique=True, index on id by primary_key
    op.create_index(op.f('ix_retrieval_traces_request_id'), 'retrieval_traces', ['request_id'], unique=False)

    # 10. interview_sessions table
    op.create_table(
        'interview_sessions',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('resume_id', UUID(as_uuid=True), sa.ForeignKey('resumes.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('user_id', UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True),
        sa.Column('status', sa.String(length=30), nullable=True, default='IN_PROGRESS'),
        sa.Column('current_difficulty', sa.Integer(), nullable=False, default=3),
        sa.Column('overall_score', sa.Float(), nullable=True),
        sa.Column('completed_questions', sa.Integer(), nullable=False, default=0),
        sa.Column('total_questions', sa.Integer(), nullable=False, default=0),
        sa.Column('category_scores', sa.JSON(), nullable=True, default=dict),
        sa.Column('session_state', sa.JSON(), nullable=True, default=dict),
        sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('next_difficulty', sa.Integer(), nullable=True),
        sa.Column('difficulty_progression_reason', sa.Text(), nullable=True),
    )
    # indexes on resume_id, user_id created by index=True, index on id by primary_key

    # 11. interview_questions table
    op.create_table(
        'interview_questions',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('session_id', UUID(as_uuid=True), sa.ForeignKey('interview_sessions.id', ondelete='CASCADE'), nullable=True, index=True),
        sa.Column('resume_id', UUID(as_uuid=True), sa.ForeignKey('resumes.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('parent_question_id', UUID(as_uuid=True), sa.ForeignKey('interview_questions.id', ondelete='SET NULL'), nullable=True),
        sa.Column('question_text', sa.Text(), nullable=False),
        sa.Column('difficulty', sa.Integer(), nullable=False, default=3),
        sa.Column('category', sa.String(length=100), nullable=False, default='Architecture'),
        sa.Column('targeted_claim', sa.Text(), nullable=True, default=''),
        sa.Column('question_type', sa.String(length=20), nullable=False, default='skills'),
        sa.Column('target_project', sa.String(length=150), nullable=True),
        sa.Column('target_entity', sa.String(length=150), nullable=True),
        sa.Column('target_claim_id', sa.String(length=100), nullable=True),
        sa.Column('target_relationship', sa.String(length=150), nullable=True),
        sa.Column('evidence_ids', sa.JSON(), nullable=False, default=list),
        sa.Column('evidence_text', sa.Text(), nullable=False, default=''),
        sa.Column('rationale', sa.Text(), nullable=False, default=''),
        sa.Column('expected_concepts', sa.JSON(), nullable=True, default=list),
        sa.Column('grounding_score', sa.Float(), nullable=False, default=1.0),
        sa.Column('relevance_score', sa.Float(), nullable=False, default=1.0),
        sa.Column('technical_quality_score', sa.Float(), nullable=False, default=1.0),
        sa.Column('retrieval_trace_id', sa.String(length=100), nullable=True),
        sa.Column('embedding', sa.JSON(), nullable=True),
        sa.Column('embedding_model', sa.String(length=100), nullable=True),
        sa.Column('assessed_difficulty', sa.Integer(), nullable=True),
        sa.Column('rubric_version', sa.String(length=50), nullable=True, default='v2.0-canonical-5level'),
        sa.Column('validation_details', sa.JSON(), nullable=True, default=dict),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    )
    # indexes on session_id, resume_id created by index=True, index on id by primary_key
    op.create_index('idx_questions_category', 'interview_questions', ['category'], unique=False)
    op.create_index('idx_questions_difficulty', 'interview_questions', ['difficulty'], unique=False)

    # 12. interview_answers table
    op.create_table(
        'interview_answers',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('question_id', UUID(as_uuid=True), sa.ForeignKey('interview_questions.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('session_id', UUID(as_uuid=True), sa.ForeignKey('interview_sessions.id', ondelete='CASCADE'), nullable=True, index=True),
        sa.Column('candidate_answer', sa.Text(), nullable=False),
        sa.Column('attempt_number', sa.Integer(), nullable=False, default=1),
        sa.Column('status', sa.String(length=30), nullable=False, default='PENDING'),
        sa.Column('overall_score', sa.Float(), nullable=True),
        sa.Column('technical_accuracy_score', sa.Float(), nullable=True),
        sa.Column('conceptual_understanding_score', sa.Float(), nullable=True),
        sa.Column('completeness_score', sa.Float(), nullable=True),
        sa.Column('depth_score', sa.Float(), nullable=True),
        sa.Column('reasoning_score', sa.Float(), nullable=True),
        sa.Column('evidence_alignment_score', sa.Float(), nullable=True),
        sa.Column('evaluation_confidence', sa.Float(), nullable=True, default=1.0),
        sa.Column('evaluation_feedback', sa.Text(), nullable=True),
        sa.Column('identified_gaps', sa.ARRAY(sa.Text()), nullable=True),
        sa.Column('strengths', sa.JSON(), nullable=True, default=list),
        sa.Column('weaknesses', sa.JSON(), nullable=True, default=list),
        sa.Column('missing_concepts', sa.JSON(), nullable=True, default=list),
        sa.Column('key_takeaways', sa.Text(), nullable=True),
        sa.Column('dimension_scores', sa.JSON(), nullable=True, default=dict),
        sa.Column('evaluator_provider', sa.String(length=50), nullable=True),
        sa.Column('evaluator_model', sa.String(length=100), nullable=True),
        sa.Column('rubric_version', sa.String(length=20), nullable=False, default='v1.0'),
        sa.Column('evaluation_latency_ms', sa.Float(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    )
    # indexes on question_id, session_id created by index=True, index on id by primary_key
    op.create_index('idx_answers_question_attempt', 'interview_answers', ['question_id', 'attempt_number'], unique=False)
    op.create_index('idx_answers_session_question_attempt', 'interview_answers', ['session_id', 'question_id', 'attempt_number'], unique=False)

    # 13. question_bank_questions table
    op.create_table(
        'question_bank_questions',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('question_id', sa.String(length=50), nullable=False, unique=True),
        sa.Column('skill', sa.String(length=100), nullable=False),
        sa.Column('topic', sa.String(length=100), nullable=False),
        sa.Column('difficulty_level', sa.Integer(), nullable=False),
        sa.Column('question_type', sa.String(length=50), nullable=False, default='Conceptual'),
        sa.Column('question', sa.Text(), nullable=False),
        sa.Column('expected_concepts', sa.ARRAY(sa.Text()), nullable=False, default=list),
        sa.Column('evaluation_rubric', sa.JSON(), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False, default=True),
        sa.Column('version', sa.Integer(), nullable=False, default=1),
        sa.Column('source', sa.String(length=50), nullable=True),
        sa.Column('author', sa.String(length=100), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), onupdate=sa.text('now()'), server_default=sa.text('now()'), nullable=True),
        sa.Column('version_num', sa.Integer(), nullable=False, default=1),
        sa.Column('last_reviewed', sa.DateTime(timezone=True), nullable=True),
        sa.Column('time_sensitive', sa.Boolean(), nullable=False, default=False),
        sa.Column('review_status', ENUM('draft', 'reviewed', 'approved', 'deprecated', 'pending', name='review_status_enum', create_type=False), nullable=False, default='draft'),
        sa.Column('usage_count', sa.Integer(), nullable=False, default=0),
        sa.Column('last_used_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('usage_by_session', JSONB, nullable=False, default=list),
        sa.Column('quality_score', sa.Integer(), nullable=False, default=3),
        sa.Column('coverage_skill', sa.String(length=100), nullable=True),
        sa.Column('coverage_topic', sa.String(length=100), nullable=True),
        sa.Column('coverage_difficulty', sa.Integer(), nullable=True),
    )
    # unique on question_id by unique=True, index on id by primary_key
    op.create_index('idx_qb_active', 'question_bank_questions', ['is_active'], unique=False)
    op.create_index('idx_qb_skill_difficulty', 'question_bank_questions', ['skill', 'difficulty_level'], unique=False)
    op.create_index('idx_qb_skill_topic', 'question_bank_questions', ['skill', 'topic'], unique=False)

    # 14. question_bank_import_logs table
    op.create_table(
        'question_bank_import_logs',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('source_file', sa.String(length=255), nullable=False),
        sa.Column('total_questions', sa.Integer(), nullable=False, default=0),
        sa.Column('imported_count', sa.Integer(), nullable=False, default=0),
        sa.Column('skipped_count', sa.Integer(), nullable=False, default=0),
        sa.Column('error_count', sa.Integer(), nullable=False, default=0),
        sa.Column('errors', sa.JSON(), nullable=True),
        sa.Column('status', sa.String(length=30), nullable=False, default='PENDING'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    )
    # index on id by primary_key

    # 15. candidate_question_history table
    op.create_table(
        'candidate_question_history',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('candidate_id', UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('question_bank_question_id', UUID(as_uuid=True), sa.ForeignKey('question_bank_questions.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('session_id', UUID(as_uuid=True), sa.ForeignKey('interview_sessions.id', ondelete='SET NULL'), nullable=True),
        sa.Column('asked_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('was_evaluated', sa.Boolean(), nullable=False, default=False),
        sa.Column('score', sa.Integer(), nullable=True),
    )
    # indexes on candidate_id, question_bank_question_id created by index=True, index on id by primary_key
    op.create_index('idx_cqh_candidate_question', 'candidate_question_history', ['candidate_id', 'question_bank_question_id'], unique=True)
    op.create_index('uq_candidate_question_history_candidate_question_session', 'candidate_question_history', ['candidate_id', 'question_bank_question_id', 'session_id'], unique=True)

    # 16. question_usage_history table
    op.create_table(
        'question_usage_history',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('question_id', UUID(as_uuid=True), sa.ForeignKey('question_bank_questions.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('session_id', UUID(as_uuid=True), sa.ForeignKey('interview_sessions.id', ondelete='SET NULL'), nullable=True, index=True),
        sa.Column('skill', sa.String(length=100), nullable=False),
        sa.Column('topic', sa.String(length=100), nullable=True),
        sa.Column('difficulty_level', sa.Integer(), nullable=False),
        sa.Column('session_type', sa.String(length=50), nullable=True),
        sa.Column('was_evaluated', sa.Boolean(), nullable=False, default=False),
        sa.Column('score', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    )
    # indexes on question_id, session_id created by index=True, index on id by primary_key
    op.create_index('idx_quh_question_session', 'question_usage_history', ['question_id', 'session_id'], unique=False)
    op.create_index('idx_quh_skill_date', 'question_usage_history', ['skill', 'created_at'], unique=False)
    op.create_index('uq_question_usage_history_question_session_type', 'question_usage_history', ['question_id', 'session_id', 'session_type'], unique=True)

    # 17. skill_coverage table
    op.create_table(
        'skill_coverage',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('skill', sa.String(length=100), nullable=False),
        sa.Column('topic', sa.String(length=100), nullable=True),
        sa.Column('difficulty_level', sa.Integer(), nullable=False),
        sa.Column('total_questions', sa.Integer(), nullable=False, default=0),
        sa.Column('active_questions', sa.Integer(), nullable=False, default=0),
        sa.Column('used_questions', sa.Integer(), nullable=False, default=0),
        sa.Column('avg_quality_score', sa.Integer(), nullable=True),
        sa.Column('is_sufficient', sa.Boolean(), nullable=False, default=False),
        sa.Column('min_required', sa.Integer(), nullable=False, default=5),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), onupdate=sa.text('now()'), server_default=sa.text('now()'), nullable=True),
    )
    # index on id by primary_key
    op.create_index('idx_sc_skill_difficulty', 'skill_coverage', ['skill', 'difficulty_level'], unique=False)
    op.create_index('idx_sc_skill_topic', 'skill_coverage', ['skill', 'topic'], unique=False)
    op.create_index('idx_sc_unique', 'skill_coverage', ['skill', 'topic', 'difficulty_level'], unique=True)

    # 18. skill_coverage_history table
    op.create_table(
        'skill_coverage_history',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('skill', sa.String(length=100), nullable=False),
        sa.Column('topic', sa.String(length=100), nullable=True),
        sa.Column('difficulty_level', sa.Integer(), nullable=False),
        sa.Column('change_type', sa.String(length=50), nullable=False),
        sa.Column('old_total', sa.Integer(), nullable=True),
        sa.Column('new_total', sa.Integer(), nullable=True),
        sa.Column('change_reason', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    )
    # index on id by primary_key
    op.create_index('idx_sch_skill_date', 'skill_coverage_history', ['skill', 'created_at'], unique=False)


def downgrade() -> None:
    """Downgrade schema: Drop all core tables."""
    op.drop_index('idx_sch_skill_date', table_name='skill_coverage_history')
    op.drop_table('skill_coverage_history')

    op.drop_index('idx_sc_unique', table_name='skill_coverage')
    op.drop_index('idx_sc_skill_topic', table_name='skill_coverage')
    op.drop_index('idx_sc_skill_difficulty', table_name='skill_coverage')
    op.drop_table('skill_coverage')

    op.drop_index('uq_question_usage_history_question_session_type', table_name='question_usage_history')
    op.drop_index('idx_quh_skill_date', table_name='question_usage_history')
    op.drop_index('idx_quh_question_session', table_name='question_usage_history')
    op.drop_table('question_usage_history')

    op.drop_index('uq_candidate_question_history_candidate_question_session', table_name='candidate_question_history')
    op.drop_index('idx_cqh_candidate_question', table_name='candidate_question_history')
    op.drop_table('candidate_question_history')

    op.drop_table('question_bank_import_logs')

    op.drop_index('idx_qb_skill_topic', table_name='question_bank_questions')
    op.drop_index('idx_qb_skill_difficulty', table_name='question_bank_questions')
    op.drop_index('idx_qb_active', table_name='question_bank_questions')
    op.drop_table('question_bank_questions')

    op.drop_index('idx_answers_session_question_attempt', table_name='interview_answers')
    op.drop_index('idx_answers_question_attempt', table_name='interview_answers')
    op.drop_table('interview_answers')

    op.drop_index('idx_questions_difficulty', table_name='interview_questions')
    op.drop_index('idx_questions_category', table_name='interview_questions')
    op.drop_table('interview_questions')

    op.drop_table('interview_sessions')

    op.drop_index(op.f('ix_retrieval_traces_request_id'), table_name='retrieval_traces')
    op.drop_table('retrieval_traces')

    op.drop_table('resume_skills')

    op.drop_index('idx_claims_status', table_name='resume_claims')
    op.drop_index('idx_claims_project', table_name='resume_claims')
    op.drop_table('resume_claims')

    op.drop_index('idx_chunks_section', table_name='resume_chunks')
    op.drop_index('idx_chunks_project', table_name='resume_chunks')
    op.drop_table('resume_chunks')

    op.drop_index('idx_relationships_section', table_name='relationships')
    op.drop_index('idx_relationships_method', table_name='relationships')
    op.drop_table('relationships')

    op.drop_index('idx_projects_identifier', table_name='projects')
    op.drop_table('projects')

    op.drop_table('resumes')

    op.drop_table('skills')

    op.drop_table('users')

    op.execute("DROP TYPE IF EXISTS review_status_enum")
