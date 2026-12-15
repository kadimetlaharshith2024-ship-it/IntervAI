"""
PostgreSQL-specific tests for unique constraints on question usage tracking.

These tests require a PostgreSQL database connection and test the actual
unique constraints that enforce idempotency.
"""
import pytest
import os
from uuid import uuid4
from datetime import datetime, timezone
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

# Skip if no PostgreSQL test database available
TEST_DB_URL = os.getenv("TEST_POSTGRES_URL", "postgresql+psycopg2://postgres:postgres@localhost:5432/intervai_test")

try:
    test_engine = create_engine(TEST_DB_URL)
    with test_engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    POSTGRES_AVAILABLE = True
except Exception:
    POSTGRES_AVAILABLE = False

pytestmark = pytest.mark.skipif(not POSTGRES_AVAILABLE, reason="PostgreSQL test database not available")


from app.core.database import Base
from app.models.question_bank import QuestionBankQuestion, QuestionUsageHistory, SkillCoverage, CandidateQuestionHistory
from app.models.interview import InterviewSession
from app.models.skill import Skill, ResumeSkill
from app.models.resume import Resume
from app.models.user import User
from app.services.question_bank_service import question_bank_service


@pytest.fixture(scope="function")
def pg_db_session():
    """Provides a fresh PostgreSQL database session for each test."""
    # Create tables (if not exist)
    Base.metadata.create_all(test_engine)
    
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    session = TestingSessionLocal()
    try:
        # Clean up any existing data from seeding
        from sqlalchemy import text
        session.execute(text("TRUNCATE TABLE skills, question_bank_questions, question_usage_history, candidate_question_history, resume_skills, resumes, interview_sessions, interview_questions, interview_answers, users, projects, relationships, resume_claims, resume_chunks, retrieval_traces RESTART IDENTITY CASCADE"))
        session.commit()
        yield session
    finally:
        session.close()
        # Don't drop tables - let session-scoped fixture manage schema


def create_test_setup(db_session):
    """Create common test data: resume, skill, candidate, session."""
    candidate_id = uuid4()
    # Create user first (required for FK constraint on interview_sessions.user_id)
    user = User(
        id=candidate_id,
        email=f"test_{candidate_id}@example.com",
        password_hash="test_hash",
        full_name="Test Candidate"
    )
    db_session.add(user)
    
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


class TestPostgreSQLUniqueConstraints:
    """Tests for PostgreSQL unique constraints on usage tracking tables."""
    
    def test_question_usage_history_unique_constraint(self, pg_db_session):
        """Test that question_usage_history enforces unique (question_id, session_id, session_type)."""
        db = pg_db_session
        setup = create_test_setup(db)
        candidate_id = setup["candidate_id"]
        session_id = setup["session_id"]
        
        # Create a question
        question = QuestionBankQuestion(
            id=uuid4(),
            question_id=f"TEST_{uuid4().hex[:8].upper()}",
            skill="Python",
            topic="Async",
            difficulty_level=3,
            question_type="Conceptual",
            question="What is async/await?",
            expected_concepts=["async", "await"],
            evaluation_rubric={},
            is_active=True,
            source="test",
            author="Test",
        )
        db.add(question)
        db.commit()
        
        # Insert first usage record
        usage1 = QuestionUsageHistory(
            question_id=question.id,
            session_id=session_id,
            candidate_id=candidate_id,
            skill="Python",
            topic="Async",
            difficulty_level=3,
            session_type="interview",
            was_evaluated=False,
        )
        db.add(usage1)
        db.commit()
        
        # Try to insert duplicate - should fail
        usage2 = QuestionUsageHistory(
            question_id=question.id,
            session_id=session_id,
            candidate_id=candidate_id,
            skill="Python",
            topic="Async",
            difficulty_level=3,
            session_type="interview",
            was_evaluated=False,
        )
        db.add(usage2)
        
        with pytest.raises(Exception) as exc_info:
            db.commit()
        
        assert "unique" in str(exc_info.value).lower() or "duplicate" in str(exc_info.value).lower()
        print("✅ test_question_usage_history_unique_constraint PASSED")
    
    def test_candidate_question_history_unique_constraint(self, pg_db_session):
        """Test that candidate_question_history enforces unique (candidate_id, question_bank_question_id, session_id)."""
        db = pg_db_session
        setup = create_test_setup(db)
        candidate_id = setup["candidate_id"]
        session_id = setup["session_id"]
        
        # Create a question
        question = QuestionBankQuestion(
            id=uuid4(),
            question_id=f"TEST_{uuid4().hex[:8].upper()}",
            skill="Python",
            topic="Async",
            difficulty_level=3,
            question_type="Conceptual",
            question="What is async/await?",
            expected_concepts=["async", "await"],
            evaluation_rubric={},
            is_active=True,
            source="test",
            author="Test",
        )
        db.add(question)
        db.commit()
        
        # Insert first history record
        history1 = CandidateQuestionHistory(
            candidate_id=candidate_id,
            question_bank_question_id=question.id,
            session_id=session_id,
            asked_at=datetime.now(timezone.utc),
            was_evaluated=False,
        )
        db.add(history1)
        db.commit()
        
        # Try to insert duplicate for same candidate/question/session - should fail
        history2 = CandidateQuestionHistory(
            candidate_id=candidate_id,
            question_bank_question_id=question.id,
            session_id=session_id,
            asked_at=datetime.now(timezone.utc),
            was_evaluated=False,
        )
        db.add(history2)
        
        with pytest.raises(Exception) as exc_info:
            db.commit()
        
        assert "unique" in str(exc_info.value).lower() or "duplicate" in str(exc_info.value).lower()
        print("✅ test_candidate_question_history_unique_constraint PASSED")
    
    def test_different_candidates_same_question_allowed(self, pg_db_session):
        """Test that different candidates can see the same question in the same session."""
        db = pg_db_session
        setup = create_test_setup(db)
        candidate_id1 = setup["candidate_id"]
        candidate_id2 = uuid4()  # Different candidate
        # Create user for candidate 2 (required for FK constraint)
        user2 = User(
            id=candidate_id2,
            email=f"test_{candidate_id2}@example.com",
            password_hash="test_hash",
            full_name="Test Candidate 2"
        )
        db.add(user2)
        db.commit()
        session_id = setup["session_id"]
        
        # Create a question
        question = QuestionBankQuestion(
            id=uuid4(),
            question_id=f"TEST_{uuid4().hex[:8].upper()}",
            skill="Python",
            topic="Async",
            difficulty_level=3,
            question_type="Conceptual",
            question="What is async/await?",
            expected_concepts=["async", "await"],
            evaluation_rubric={},
            is_active=True,
            source="test",
            author="Test",
        )
        db.add(question)
        db.commit()
        
        # Candidate 1 sees the question
        history1 = CandidateQuestionHistory(
            candidate_id=candidate_id1,
            question_bank_question_id=question.id,
            session_id=session_id,
            asked_at=datetime.now(timezone.utc),
            was_evaluated=False,
        )
        db.add(history1)
        db.commit()
        
        # Candidate 2 sees the SAME question in SAME session - should be allowed
        history2 = CandidateQuestionHistory(
            candidate_id=candidate_id2,
            question_bank_question_id=question.id,
            session_id=session_id,
            asked_at=datetime.now(timezone.utc),
            was_evaluated=False,
        )
        db.add(history2)
        db.commit()  # Should succeed
        
        # Verify both records exist
        count = db.query(CandidateQuestionHistory).filter(
            CandidateQuestionHistory.question_bank_question_id == question.id,
            CandidateQuestionHistory.session_id == session_id
        ).count()
        assert count == 2
        print("✅ test_different_candidates_same_question_allowed PASSED")
    
    def test_same_candidate_different_sessions_allowed(self, pg_db_session):
        """Test that same candidate can see same question in different sessions."""
        db = pg_db_session
        setup = create_test_setup(db)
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
        db.add(session2)
        db.commit()
        
        # Create a question
        question = QuestionBankQuestion(
            id=uuid4(),
            question_id=f"TEST_{uuid4().hex[:8].upper()}",
            skill="Python",
            topic="Async",
            difficulty_level=3,
            question_type="Conceptual",
            question="What is async/await?",
            expected_concepts=["async", "await"],
            evaluation_rubric={},
            is_active=True,
            source="test",
            author="Test",
        )
        db.add(question)
        db.commit()
        
        # Session 1
        history1 = CandidateQuestionHistory(
            candidate_id=candidate_id,
            question_bank_question_id=question.id,
            session_id=session_id1,
            asked_at=datetime.now(timezone.utc),
            was_evaluated=False,
        )
        db.add(history1)
        db.commit()
        
        # Session 2 - same candidate, same question - should be allowed
        history2 = CandidateQuestionHistory(
            candidate_id=candidate_id,
            question_bank_question_id=question.id,
            session_id=session_id2,
            asked_at=datetime.now(timezone.utc),
            was_evaluated=False,
        )
        db.add(history2)
        db.commit()  # Should succeed
        
        # Verify both records exist
        count = db.query(CandidateQuestionHistory).filter(
            CandidateQuestionHistory.candidate_id == candidate_id,
            CandidateQuestionHistory.question_bank_question_id == question.id
        ).count()
        assert count == 2
        print("✅ test_same_candidate_different_sessions_allowed PASSED")


if __name__ == "__main__":
    if POSTGRES_AVAILABLE:
        pytest.main([__file__, "-v"])
    else:
        print("PostgreSQL test database not available. Set TEST_POSTGRES_URL environment variable.")
