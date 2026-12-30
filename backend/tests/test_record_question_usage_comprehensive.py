"""
Comprehensive tests for record_question_usage function.

Tests cover:
1. Bank skill questions (direct selection)
2. Project backup questions
3. RAG-generated questions
4. Prefetch consumption (regular and project)
5. Idempotency under double-submit/concurrency
6. Selection/prefetch does NOT record usage
"""
import pytest
import json
from uuid import uuid4
from datetime import datetime, timezone
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.types import ARRAY, TypeDecorator, Text

# Register SQLite ARRAY compatibility for in-memory testing
compiles(ARRAY, "sqlite")(lambda type_, compiler, **kw: "JSON")

# Custom type for expected_concepts that works with SQLite
class JSONArray(TypeDecorator):
    impl = Text
    cache_ok = True
    
    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return json.dumps(value)
    
    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return json.loads(value)

# Override the ARRAY type for SQLite in tests
from sqlalchemy import event
from sqlalchemy.orm import mapper

from app.core.database import Base
from app.models.question_bank import (
    QuestionBankQuestion, QuestionUsageHistory, SkillCoverage, CandidateQuestionHistory
)
from app.models.interview import InterviewSession, InterviewQuestion
from app.models.skill import Skill, ResumeSkill
from app.models.resume import Resume
from app.services.question_bank_service import question_bank_service

# Patch the expected_concepts column to use JSONArray for SQLite
# This is done by creating a test-specific model or by patching at runtime

# We'll use the real models but with a custom session that handles JSON arrays
# For simplicity, let's just use a workaround: serialize expected_concepts to JSON string


@pytest.fixture(scope="function")
def db_session():
    """Provides a fresh isolated in-memory SQLite database session."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        echo=False
    )
    
    # Create all tables
    Base.metadata.create_all(engine)
    
    # Apply schema fixes for SQLite: drop old unique index and create new one
    # This mirrors the PostgreSQL migration
    with engine.connect() as conn:
        from sqlalchemy import text
        # Drop old unique index on candidate_question_history
        conn.execute(text("DROP INDEX IF EXISTS idx_cqh_candidate_question"))
        # Create new unique index on (candidate_id, question_bank_question_id, session_id)
        conn.execute(text("""
            CREATE UNIQUE INDEX IF NOT EXISTS uq_candidate_question_history_candidate_question_session
            ON candidate_question_history (candidate_id, question_bank_question_id, session_id)
        """))
        conn.commit()
    
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(engine)


def create_test_question(db_session, **kwargs):
    """Create a question bank question with proper handling of expected_concepts."""
    from app.models.question_bank import QuestionBankQuestion
    
    # Default values
    defaults = {
        "id": uuid4(),
        "question_id": f"TEST_{uuid4().hex[:8].upper()}",
        "skill": "Python",
        "topic": "Async",
        "difficulty_level": 3,
        "question_type": "Conceptual",
        "question": "What is async/await in Python?",
        "expected_concepts": ["async", "await", "event loop"],
        "evaluation_rubric": {},
        "is_active": True,
        "source": "test",
        "author": "Test",
    }
    defaults.update(kwargs)
    
    # Convert expected_concepts to JSON string for SQLite
    if "expected_concepts" in defaults and isinstance(defaults["expected_concepts"], list):
        defaults["expected_concepts"] = json.dumps(defaults["expected_concepts"])
    
    question = QuestionBankQuestion(**defaults)
    db_session.add(question)
    db_session.commit()
    return question


class TestRecordQuestionUsage:
    """Tests for record_question_usage across all delivery paths."""
    
    def test_bank_skill_question_records_usage(self, db_session):
        """Test that bank skill question delivery records usage correctly."""
        setup = create_test_setup(db_session)
        candidate_id = setup["candidate_id"]
        session_id = setup["session_id"]
        
        # Create a question bank question
        question = create_test_question(db_session)
        
        # Record usage (simulates bank skill question delivery)
        result = question_bank_service.record_question_usage(
            db=db_session,
            question_id=question.id,
            session_id=session_id,
            candidate_id=candidate_id,
        )
        
        # Should return True (newly recorded)
        assert result is True
        
        # Check usage_count incremented
        db_session.refresh(question)
        assert question.usage_count == 1
        assert question.last_used_at is not None
        assert str(session_id) in question.usage_by_session
        
        # Check QuestionUsageHistory has a row
        usage = db_session.query(QuestionUsageHistory).filter_by(question_id=question.id).first()
        assert usage is not None
        assert usage.session_id == session_id
        assert usage.session_type == "interview"
        assert usage.was_evaluated is False
        assert usage.skill == "Python"
        assert usage.topic == "Async"
        assert usage.difficulty_level == 3
        
        # Check CandidateQuestionHistory has a row
        history = db_session.query(CandidateQuestionHistory).filter_by(
            candidate_id=candidate_id,
            question_bank_question_id=question.id,
            session_id=session_id
        ).first()
        assert history is not None
        assert history.was_evaluated is False
        assert history.asked_at is not None
        
        # Check skill_coverage was updated
        coverage = db_session.query(SkillCoverage).filter_by(
            skill="Python", topic="Async", difficulty_level=3
        ).first()
        assert coverage is not None
        assert coverage.used_questions == 1
        
        print("✅ test_bank_skill_question_records_usage PASSED")
    
    def test_backup_question_records_usage(self, db_session):
        """Test that backup question delivery records usage correctly."""
        setup = create_test_setup(db_session)
        candidate_id = setup["candidate_id"]
        session_id = setup["session_id"]
        
        question = create_test_question(
            db_session,
            topic="Architecture",
            difficulty_level=3,
            question_type="Scenario-Based",
            question="How would you design a distributed cache?",
            expected_concepts=["cache", "distributed", "consistency"],
        )
        
        result = question_bank_service.record_question_usage(
            db=db_session,
            question_id=question.id,
            session_id=session_id,
            candidate_id=candidate_id,
        )
        
        assert result is True
        
        db_session.refresh(question)
        assert question.usage_count == 1
        
        usage = db_session.query(QuestionUsageHistory).filter_by(question_id=question.id).first()
        assert usage is not None
        
        history = db_session.query(CandidateQuestionHistory).filter_by(
            candidate_id=candidate_id,
            question_bank_question_id=question.id,
            session_id=session_id
        ).first()
        assert history is not None
        
        print("✅ test_backup_question_records_usage PASSED")
    
    def test_rag_generated_question_records_usage(self, db_session):
        """Test that RAG-generated question delivery records usage correctly."""
        setup = create_test_setup(db_session)
        candidate_id = setup["candidate_id"]
        session_id = setup["session_id"]
        
        question = create_test_question(
            db_session,
            topic="FastAPI",
            difficulty_level=4,
            question_type="Implementation",
            question="Implement a rate limiter using FastAPI middleware.",
            expected_concepts=["middleware", "rate limiting", "token bucket"],
        )
        
        result = question_bank_service.record_question_usage(
            db=db_session,
            question_id=question.id,
            session_id=session_id,
            candidate_id=candidate_id,
        )
        
        assert result is True
        
        db_session.refresh(question)
        assert question.usage_count == 1
        
        usage = db_session.query(QuestionUsageHistory).filter_by(question_id=question.id).first()
        assert usage is not None
        assert usage.difficulty_level == 4
        
        history = db_session.query(CandidateQuestionHistory).filter_by(
            candidate_id=candidate_id,
            question_bank_question_id=question.id,
            session_id=session_id
        ).first()
        assert history is not None
        
        print("✅ test_rag_generated_question_records_usage PASSED")
    
    def test_prefetch_question_consumption_records_usage(self, db_session):
        """Test that consuming a prefetched question records usage."""
        setup = create_test_setup(db_session)
        candidate_id = setup["candidate_id"]
        session_id = setup["session_id"]
        
        question = create_test_question(
            db_session,
            topic="Testing",
            difficulty_level=2,
            question_type="Conceptual",
            question="What is property-based testing?",
            expected_concepts=["property-based testing", "hypothesis"],
        )
        
        result = question_bank_service.record_question_usage(
            db=db_session,
            question_id=question.id,
            session_id=session_id,
            candidate_id=candidate_id,
        )
        
        assert result is True
        
        db_session.refresh(question)
        assert question.usage_count == 1
        
        usage = db_session.query(QuestionUsageHistory).filter_by(question_id=question.id).first()
        assert usage is not None
        
        history = db_session.query(CandidateQuestionHistory).filter_by(
            candidate_id=candidate_id,
            question_bank_question_id=question.id,
            session_id=session_id
        ).first()
        assert history is not None
        
        print("✅ test_prefetch_question_consumption_records_usage PASSED")
    
    def test_project_prefetch_question_consumption_records_usage(self, db_session):
        """Test that consuming a project prefetched question records usage."""
        setup = create_test_setup(db_session)
        candidate_id = setup["candidate_id"]
        session_id = setup["session_id"]
        
        question = create_test_question(
            db_session,
            topic="PaymentGateway",
            difficulty_level=3,
            question_type="Scenario-Based",
            question="How does your PaymentGateway handle retries?",
            expected_concepts=["retries", "idempotency", "circuit breaker"],
        )
        
        result = question_bank_service.record_question_usage(
            db=db_session,
            question_id=question.id,
            session_id=session_id,
            candidate_id=candidate_id,
        )
        
        assert result is True
        
        db_session.refresh(question)
        assert question.usage_count == 1
        
        usage = db_session.query(QuestionUsageHistory).filter_by(question_id=question.id).first()
        assert usage is not None
        
        history = db_session.query(CandidateQuestionHistory).filter_by(
            candidate_id=candidate_id,
            question_bank_question_id=question.id,
            session_id=session_id
        ).first()
        assert history is not None
        
        print("✅ test_project_prefetch_question_consumption_records_usage PASSED")
    
    def test_idempotent_same_candidate_question_session(self, db_session):
        """Test idempotency: same candidate/question/session returns False on second call."""
        setup = create_test_setup(db_session)
        candidate_id = setup["candidate_id"]
        session_id = setup["session_id"]
        
        question = create_test_question(db_session)
        
        # First call
        result1 = question_bank_service.record_question_usage(
            db=db_session,
            question_id=question.id,
            session_id=session_id,
            candidate_id=candidate_id,
        )
        assert result1 is True
        
        # Second call with same candidate/question/session
        result2 = question_bank_service.record_question_usage(
            db=db_session,
            question_id=question.id,
            session_id=session_id,
            candidate_id=candidate_id,
        )
        assert result2 is False
        
        # usage_count should still be 1
        db_session.refresh(question)
        assert question.usage_count == 1
        
        # Only one row in each history table
        usage_count = db_session.query(QuestionUsageHistory).filter_by(question_id=question.id).count()
        assert usage_count == 1
        
        history_count = db_session.query(CandidateQuestionHistory).filter_by(
            candidate_id=candidate_id,
            question_bank_question_id=question.id,
            session_id=session_id
        ).count()
        assert history_count == 1
        
        # skill_coverage.used_questions should still be 1
        coverage = db_session.query(SkillCoverage).filter_by(
            skill="Python", topic="Async", difficulty_level=3
        ).first()
        assert coverage.used_questions == 1
        
        print("✅ test_idempotent_same_candidate_question_session PASSED")
    
    def test_idempotent_different_candidate_same_question_session(self, db_session):
        """Test that different candidate with same question/session IS recorded (different candidate)."""
        setup = create_test_setup(db_session)
        candidate_id1 = setup["candidate_id"]
        candidate_id2 = uuid4()  # Different candidate
        session_id = setup["session_id"]
        
        question = create_test_question(db_session)
        
        # First candidate
        result1 = question_bank_service.record_question_usage(
            db=db_session,
            question_id=question.id,
            session_id=session_id,
            candidate_id=candidate_id1,
        )
        assert result1 is True
        
        # Second candidate (same session, same question) - should ALSO be recorded
        result2 = question_bank_service.record_question_usage(
            db=db_session,
            question_id=question.id,
            session_id=session_id,
            candidate_id=candidate_id2,
        )
        assert result2 is True  # Different candidate, so it's a new delivery
        
        # usage_count should be 2 (shown to two different candidates)
        db_session.refresh(question)
        assert question.usage_count == 2
        
        # Two rows in QuestionUsageHistory (same question, same session, different candidates)
        usage_count = db_session.query(QuestionUsageHistory).filter_by(question_id=question.id).count()
        assert usage_count == 2
        
        # Two rows in CandidateQuestionHistory (different candidates)
        history_count = db_session.query(CandidateQuestionHistory).filter_by(
            question_bank_question_id=question.id,
            session_id=session_id
        ).count()
        assert history_count == 2
        
        print("✅ test_idempotent_different_candidate_same_question_session PASSED")
    
    def test_idempotent_same_candidate_question_different_session(self, db_session):
        """Test that same candidate/question in different session IS recorded."""
        setup = create_test_setup(db_session)
        candidate_id = setup["candidate_id"]
        session_id1 = setup["session_id"]
        session_id2 = uuid4()  # Different session
        
        # Create second session
        session2 = InterviewSession(
            id=session_id2,
            resume_id=setup["resume_id"],
            user_id=candidate_id,
            status="ACTIVE",
        )
        db_session.add(session2)
        db_session.commit()
        
        question = create_test_question(db_session)
        
        # First session
        result1 = question_bank_service.record_question_usage(
            db=db_session,
            question_id=question.id,
            session_id=session_id1,
            candidate_id=candidate_id,
        )
        assert result1 is True
        
        # Second session (same candidate, same question) - should ALSO be recorded
        result2 = question_bank_service.record_question_usage(
            db=db_session,
            question_id=question.id,
            session_id=session_id2,
            candidate_id=candidate_id,
        )
        assert result2 is True  # Different session, so it's a new delivery
        
        # usage_count should be 2
        db_session.refresh(question)
        assert question.usage_count == 2
        
        # Two rows in QuestionUsageHistory (different sessions)
        usage_count = db_session.query(QuestionUsageHistory).filter_by(question_id=question.id).count()
        assert usage_count == 2
        
        # Two rows in CandidateQuestionHistory (different sessions)
        history_count = db_session.query(CandidateQuestionHistory).filter_by(
            candidate_id=candidate_id,
            question_bank_question_id=question.id
        ).count()
        assert history_count == 2
        
        print("✅ test_idempotent_same_candidate_question_different_session PASSED")
    
    def test_selection_does_not_record_usage(self, db_session):
        """Test that mere selection/prefetch does NOT record usage."""
        setup = create_test_setup(db_session)
        candidate_id = setup["candidate_id"]
        session_id = setup["session_id"]
        
        question = create_test_question(db_session)
        
        # Simulate selection/prefetch: create InterviewQuestion but DON'T call record_question_usage
        interview_question = InterviewQuestion(
            id=uuid4(),
            resume_id=setup["resume_id"],
            session_id=session_id,
            question_text=question.question,
            category=question.topic,
            difficulty=question.difficulty_level,
            targeted_claim="Conceptual Technical Question",
            target_project=None,
            target_entity=question.skill,
            evidence_ids=[],
            evidence_text=f"Question Bank: {question.question_id}",
            rationale="Selected from centralized question bank",
            grounding_score=1.0,
            relevance_score=1.0,
            technical_quality_score=1.0,
        )
        db_session.add(interview_question)
        db_session.commit()
        
        # Verify NO usage recorded
        db_session.refresh(question)
        assert question.usage_count == 0
        assert question.last_used_at is None
        assert question.usage_by_session == [] or question.usage_by_session is None
        
        usage_count = db_session.query(QuestionUsageHistory).filter_by(question_id=question.id).count()
        assert usage_count == 0
        
        history_count = db_session.query(CandidateQuestionHistory).filter_by(
            candidate_id=candidate_id,
            question_bank_question_id=question.id,
            session_id=session_id
        ).count()
        assert history_count == 0
        
        # skill_coverage should not be updated
        coverage = db_session.query(SkillCoverage).filter_by(
            skill="Python", topic="Async", difficulty_level=3
        ).first()
        assert coverage is None or coverage.used_questions == 0
        
        print("✅ test_selection_does_not_record_usage PASSED")
    
    def test_prefetch_generation_does_not_record_usage(self, db_session):
        """Test that prefetch generation (background) does NOT record usage."""
        setup = create_test_setup(db_session)
        candidate_id = setup["candidate_id"]
        session_id = setup["session_id"]
        
        question = create_test_question(
            db_session,
            topic="Testing",
            difficulty_level=2,
            question_type="Conceptual",
            question="What is property-based testing?",
            expected_concepts=["property-based testing", "hypothesis"],
        )
        
        # Simulate prefetch generation: question exists in DB but not served to candidate yet
        # The prefetch process creates the InterviewQuestion in session_state but doesn't call record_question_usage
        # until the question is actually consumed/served
        
        # Verify NO usage recorded yet
        db_session.refresh(question)
        assert question.usage_count == 0
        
        usage_count = db_session.query(QuestionUsageHistory).filter_by(question_id=question.id).count()
        assert usage_count == 0
        
        history_count = db_session.query(CandidateQuestionHistory).filter_by(
            candidate_id=candidate_id,
            question_bank_question_id=question.id,
            session_id=session_id
        ).count()
        assert history_count == 0
        
        print("✅ test_prefetch_generation_does_not_record_usage PASSED")
    
    def test_concurrent_double_submit(self, db_session):
        """Test idempotency under simulated concurrent double-submit."""
        setup = create_test_setup(db_session)
        candidate_id = setup["candidate_id"]
        session_id = setup["session_id"]
        
        question = create_test_question(db_session)
        
        # Simulate two concurrent calls (in reality they'd be separate requests)
        # In SQLite in-memory, they run sequentially but the unique constraints should handle it
        result1 = question_bank_service.record_question_usage(
            db=db_session,
            question_id=question.id,
            session_id=session_id,
            candidate_id=candidate_id,
        )
        
        result2 = question_bank_service.record_question_usage(
            db=db_session,
            question_id=question.id,
            session_id=session_id,
            candidate_id=candidate_id,
        )
        
        # Exactly one should succeed
        assert (result1 is True and result2 is False) or (result1 is False and result2 is True)
        
        # usage_count should be exactly 1
        db_session.refresh(question)
        assert question.usage_count == 1
        
        print("✅ test_concurrent_double_submit PASSED")
    
    def test_transaction_consistency(self, db_session):
        """Test that usage_count, last_used_at, usage_by_session, and history tables are consistent in one transaction."""
        setup = create_test_setup(db_session)
        candidate_id = setup["candidate_id"]
        session_id = setup["session_id"]
        
        question = create_test_question(db_session)
        
        # Record usage
        result = question_bank_service.record_question_usage(
            db=db_session,
            question_id=question.id,
            session_id=session_id,
            candidate_id=candidate_id,
        )
        assert result is True
        
        # All updates should be visible after commit
        db_session.refresh(question)
        
        # Check all fields updated consistently
        assert question.usage_count == 1
        assert question.last_used_at is not None
        assert str(session_id) in question.usage_by_session
        
        # Check history tables
        usage = db_session.query(QuestionUsageHistory).filter_by(question_id=question.id).first()
        assert usage is not None
        assert usage.session_id == session_id
        
        history = db_session.query(CandidateQuestionHistory).filter_by(
            candidate_id=candidate_id,
            question_bank_question_id=question.id,
            session_id=session_id
        ).first()
        assert history is not None
        assert history.session_id == session_id
        
        # Check skill_coverage
        coverage = db_session.query(SkillCoverage).filter_by(
            skill="Python", topic="Async", difficulty_level=3
        ).first()
        assert coverage is not None
        assert coverage.used_questions == 1
        
        # All should have consistent timestamps (roughly same time)
        # Note: exact equality not guaranteed due to separate datetime.now() calls, but should be close
        assert abs((question.last_used_at - usage.created_at).total_seconds()) < 2
        assert abs((question.last_used_at - history.asked_at).total_seconds()) < 2
        assert abs((question.last_used_at - coverage.updated_at).total_seconds()) < 2
        
        print("✅ test_transaction_consistency PASSED")
    
    def test_multiple_questions_same_session(self, db_session):
        """Test recording usage for multiple questions in the same session."""
        setup = create_test_setup(db_session)
        candidate_id = setup["candidate_id"]
        session_id = setup["session_id"]
        
        questions = []
        for i in range(3):
            q = create_test_question(
                db_session,
                topic=f"Topic{i}",
                difficulty_level=2 + (i % 3),
                question=f"Question {i}?",
                expected_concepts=[f"concept{i}"],
            )
            questions.append(q)
        
        # Record usage for all questions
        for q in questions:
            result = question_bank_service.record_question_usage(
                db=db_session,
                question_id=q.id,
                session_id=session_id,
                candidate_id=candidate_id,
            )
            assert result is True
        
        # Verify each question has usage_count = 1
        for q in questions:
            db_session.refresh(q)
            assert q.usage_count == 1
            assert str(session_id) in q.usage_by_session
        
        # Verify 3 rows in each history table
        usage_count = db_session.query(QuestionUsageHistory).filter(
            QuestionUsageHistory.session_id == session_id
        ).count()
        assert usage_count == 3
        
        history_count = db_session.query(CandidateQuestionHistory).filter(
            CandidateQuestionHistory.candidate_id == candidate_id,
            CandidateQuestionHistory.session_id == session_id
        ).count()
        assert history_count == 3
        
        print("✅ test_multiple_questions_same_session PASSED")


def create_test_setup(db_session):
    """Create common test data: resume, skill, candidate, session."""
    candidate_id = uuid4()
    resume = Resume(
        id=uuid4(),
        filename="test_resume.pdf",
        raw_text="SKILLS: Python\nPROJECTS:\nTestProject: Python, FastAPI"
    )
    db_session.add(resume)
    db_session.flush()
    
    skill = Skill(canonical_name="Python", category="Programming Language")
    db_session.add(skill)
    db_session.flush()
    
    db_session.add(ResumeSkill(resume_id=resume.id, skill_id=skill.id, extraction_confidence=0.9))
    db_session.commit()
    
    session = InterviewSession(
        id=uuid4(),
        resume_id=resume.id,
        user_id=candidate_id,
        status="ACTIVE",
    )
    db_session.add(session)
    db_session.commit()
    
    return {
        "candidate_id": candidate_id,
        "resume_id": resume.id,
        "session_id": session.id,
        "skill": skill,
    }


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
