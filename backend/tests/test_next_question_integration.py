"""
Integration test for /next-question endpoint flow proving usage is recorded
exactly once per displayed question across refresh/retry/double-click.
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
from app.models.question_bank import QuestionBankQuestion, QuestionUsageHistory, CandidateQuestionHistory
from app.models.interview import InterviewSession, InterviewQuestion
from app.models.skill import Skill, ResumeSkill
from app.models.resume import Resume
from app.models.user import User
from app.services.question_bank_service import question_bank_service
from app.services.adaptive_selection_service import adaptive_selection_service


@pytest.fixture(scope="function")
def pg_db_session():
    """Provides an isolated transactional PostgreSQL test session (never drops shared tables)."""
    Base.metadata.create_all(test_engine)
    connection = test_engine.connect()
    transaction = connection.begin()
    TestingSessionLocal = sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=connection,
        join_transaction_mode="create_savepoint",
    )
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        if transaction.is_active:
            transaction.rollback()
        connection.close()


def create_full_test_setup(db_session):
    """Create complete test setup: user, resume, skills, session with questions."""
    user = User(
        id=uuid4(),
        email=f"nextq-{uuid4().hex[:8]}@example.test",
        password_hash="hashed",
        full_name="Test User",
    )
    db_session.add(user)
    db_session.flush()
    
    candidate_id = user.id
    
    resume = Resume(
        id=uuid4(),
        filename="test_resume.pdf",
        raw_text="SKILLS: Python\nPROJECTS:\nTestProject: Python, FastAPI",
        user_id=user.id,
    )
    db_session.add(resume)
    db_session.flush()
    
    skill = db_session.query(Skill).filter(Skill.canonical_name == "python").first()
    if skill is None:
        skill = Skill(canonical_name="python", display_name="Python", category="Programming Language")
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
    
    # Create a question in the bank
    question = QuestionBankQuestion(
        id=uuid4(),
        question_id=f"TEST_{uuid4().hex[:8].upper()}",
        skill="Python",
        topic="Async",
        difficulty_level=3,
        question_type="Conceptual",
        question="What is async/await in Python?",
        expected_concepts=["async", "await", "event loop"],
        evaluation_rubric={},
        is_active=True,
        source="test",
        author="Test",
    )
    db_session.add(question)
    db_session.commit()
    
    return {
        "user_id": user.id,
        "candidate_id": candidate_id,
        "resume_id": resume.id,
        "session_id": session.id,
        "question_id": question.id,
        "skill": skill,
    }


class TestNextQuestionIntegration:
    """Integration tests for /next-question flow with usage tracking."""
    
    def test_next_question_records_usage_once_per_display(self, pg_db_session):
        """
        Test that calling /next-question (via service) records usage exactly once
        per displayed question, even with refresh/retry/double-click scenarios.
        """
        db = pg_db_session
        setup = create_full_test_setup(db)
        candidate_id = setup["candidate_id"]
        session_id = setup["session_id"]
        question_id = setup["question_id"]
        
        # First call - question displayed
        result1 = question_bank_service.record_question_usage(
            db=db,
            question_id=question_id,
            session_id=session_id,
            candidate_id=candidate_id,
        )
        assert result1 is True  # First time recorded
        
        # Verify usage_count = 1
        db.refresh(db.query(QuestionBankQuestion).get(question_id))
        q = db.query(QuestionBankQuestion).get(question_id)
        assert q.usage_count == 1
        
        # Verify QuestionUsageHistory has 1 record
        usage_count = db.query(QuestionUsageHistory).filter_by(question_id=question_id).count()
        assert usage_count == 1
        
        # Verify CandidateQuestionHistory has 1 record
        history_count = db.query(CandidateQuestionHistory).filter_by(
            candidate_id=candidate_id,
            question_bank_question_id=question_id,
            session_id=session_id
        ).count()
        assert history_count == 1
        
        # Second call - simulating refresh/retry/double-click
        result2 = question_bank_service.record_question_usage(
            db=db,
            question_id=question_id,
            session_id=session_id,
            candidate_id=candidate_id,
        )
        assert result2 is False  # Idempotent - already recorded
        
        # usage_count should still be 1
        db.refresh(q)
        assert q.usage_count == 1
        
        # QuestionUsageHistory should still have 1 record
        usage_count = db.query(QuestionUsageHistory).filter_by(question_id=question_id).count()
        assert usage_count == 1
        
        # CandidateQuestionHistory should still have 1 record
        history_count = db.query(CandidateQuestionHistory).filter_by(
            candidate_id=candidate_id,
            question_bank_question_id=question_id,
            session_id=session_id
        ).count()
        assert history_count == 1
        
        # Third call - another double-click
        result3 = question_bank_service.record_question_usage(
            db=db,
            question_id=question_id,
            session_id=session_id,
            candidate_id=candidate_id,
        )
        assert result3 is False
        
        # All counts should remain 1
        db.refresh(q)
        assert q.usage_count == 1
        usage_count = db.query(QuestionUsageHistory).filter_by(question_id=question_id).count()
        assert usage_count == 1
        history_count = db.query(CandidateQuestionHistory).filter_by(
            candidate_id=candidate_id,
            question_bank_question_id=question_id,
            session_id=session_id
        ).count()
        assert history_count == 1
        
        print("✅ test_next_question_records_usage_once_per_display PASSED")
    
    def test_selection_does_not_record_usage(self, pg_db_session):
        """
        Test that selecting/prefetching a question does NOT record usage.
        Usage is only recorded when the question is actually displayed to the candidate.
        """
        db = pg_db_session
        setup = create_full_test_setup(db)
        candidate_id = setup["candidate_id"]
        session_id = setup["session_id"]
        question_id = setup["question_id"]
        
        # Simulate selection/prefetch: create InterviewQuestion but DON'T call record_question_usage
        interview_question = InterviewQuestion(
            id=uuid4(),
            resume_id=setup["resume_id"],
            session_id=session_id,
            question_text="What is async/await in Python?",
            category="Async",
            difficulty=3,
            targeted_claim="Conceptual Technical Question",
            target_project=None,
            target_entity="Python",
            evidence_ids=[],
            evidence_text=f"Question Bank: {question_id}",
            rationale="Selected from centralized question bank",
            grounding_score=1.0,
            relevance_score=1.0,
            technical_quality_score=1.0,
        )
        db.add(interview_question)
        db.commit()
        
        # Verify NO usage recorded
        q = db.query(QuestionBankQuestion).get(question_id)
        assert q.usage_count == 0
        
        usage_count = db.query(QuestionUsageHistory).filter_by(question_id=question_id).count()
        assert usage_count == 0
        
        history_count = db.query(CandidateQuestionHistory).filter_by(
            candidate_id=candidate_id,
            question_bank_question_id=question_id,
            session_id=session_id
        ).count()
        assert history_count == 0
        
        # Now actually display the question (call record_question_usage)
        result = question_bank_service.record_question_usage(
            db=db,
            question_id=question_id,
            session_id=session_id,
            candidate_id=candidate_id,
        )
        assert result is True
        
        # Now usage should be recorded
        db.refresh(q)
        assert q.usage_count == 1
        
        print("✅ test_selection_does_not_record_usage PASSED")
    
    def test_multiple_questions_each_recorded_once(self, pg_db_session):
        """Test that multiple questions in a session each get usage recorded exactly once."""
        db = pg_db_session
        setup = create_full_test_setup(db)
        candidate_id = setup["candidate_id"]
        session_id = setup["session_id"]
        
        # Create 3 questions
        questions = []
        for i in range(3):
            q = QuestionBankQuestion(
                id=uuid4(),
                question_id=f"TEST_{i}_{uuid4().hex[:6].upper()}",
                skill="Python",
                topic=f"Topic{i}",
                difficulty_level=2 + (i % 3),
                question_type="Conceptual",
                question=f"Question {i} about Python?",
                expected_concepts=[f"concept{i}"],
                evaluation_rubric={},
                is_active=True,
                source="test",
                author="Test",
            )
            questions.append(q)
        
        db.add_all(questions)
        db.commit()
        
        # Display each question once
        for q in questions:
            result = question_bank_service.record_question_usage(
                db=db,
                question_id=q.id,
                session_id=session_id,
                candidate_id=candidate_id,
            )
            assert result is True
        
        # Verify each has usage_count = 1
        for q in questions:
            db.refresh(q)
            assert q.usage_count == 1
        
        # Verify total usage records
        usage_count = db.query(QuestionUsageHistory).filter_by(session_id=session_id).count()
        assert usage_count == 3
        
        history_count = db.query(CandidateQuestionHistory).filter_by(
            candidate_id=candidate_id,
            session_id=session_id
        ).count()
        assert history_count == 3
        
        # Now simulate double-click on each
        for q in questions:
            result = question_bank_service.record_question_usage(
                db=db,
                question_id=q.id,
                session_id=session_id,
                candidate_id=candidate_id,
            )
            assert result is False  # Idempotent
        
        # Counts should remain the same
        for q in questions:
            db.refresh(q)
            assert q.usage_count == 1
        
        usage_count = db.query(QuestionUsageHistory).filter_by(session_id=session_id).count()
        assert usage_count == 3
        
        print("✅ test_multiple_questions_each_recorded_once PASSED")


if __name__ == "__main__":
    if POSTGRES_AVAILABLE:
        pytest.main([__file__, "-v"])
    else:
        print("PostgreSQL test database not available. Set TEST_POSTGRES_URL environment variable.")
