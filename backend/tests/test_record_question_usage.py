import pytest
from uuid import uuid4
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
import json
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.types import ARRAY
compiles(ARRAY, "sqlite")(lambda type_, compiler, **kw: "JSON")

from app.core.database import Base
from app.models.question_bank import QuestionBankQuestion, QuestionUsageHistory, SkillCoverage, CandidateQuestionHistory
from app.models.interview import InterviewSession
from app.models.skill import Skill, ResumeSkill
from app.models.resume import Resume
from app.services.question_bank_service import question_bank_service


@pytest.fixture(scope="function")
def db_session():
    """Provides a fresh isolated in-memory SQLite database session."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        echo=False
    )
    Base.metadata.create_all(engine)
    
    # Apply schema fixes for SQLite: drop old unique index and create new one
    with engine.connect() as conn:
        from sqlalchemy import text
        conn.execute(text("DROP INDEX IF EXISTS idx_cqh_candidate_question"))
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


def test_record_question_usage_when_question_served(db_session):
    """
    Test that record_question_usage is called when a question is served,
    and that it:
    1. Inserts a row into question_usage_history
    2. Increments usage_count on the question
    3. Updates skill_coverage.used_questions
    """
    db = db_session
    
    # Create test data
    resume = Resume(
        id=uuid4(),
        filename="test_resume.pdf",
        raw_text="SKILLS: Python\nPROJECTS:\nTestProject: Python, FastAPI"
    )
    db.add(resume)
    db.flush()
    
    skill = Skill(canonical_name="Python", category="Programming Language")
    db.add(skill)
    db.flush()
    
    db.add(ResumeSkill(resume_id=resume.id, skill_id=skill.id, extraction_confidence=0.9))
    db.commit()
    
    question = QuestionBankQuestion(
        id=uuid4(),
        question_id=f"TEST_{uuid4().hex[:8].upper()}",
        skill="Python",
        topic="Async",
        difficulty_level=3,
        question_type="Conceptual",
        question="What is async/await in Python?",
        expected_concepts=json.dumps(["async", "await", "event loop"]),
        evaluation_rubric={},
        is_active=True,
        source="test",
        author="Test",
    )
    db.add(question)
    db.commit()
    
    # Check initial state
    q = db.query(QuestionBankQuestion).filter_by(id=question.id).first()
    assert q.usage_count == 0
    
    # Check skill_coverage is empty initially
    cov = db.query(SkillCoverage).filter_by(skill="Python", topic="Async", difficulty_level=3).first()
    assert cov is None or cov.used_questions == 0
    
    # Call record_question_usage
    session_id = uuid4()
    candidate_id = uuid4()
    result = question_bank_service.record_question_usage(
        db=db,
        question_id=question.id,
        session_id=session_id,
        candidate_id=candidate_id,
    )
    
    # Should return True (newly recorded)
    assert result is True
    
    # Check usage_count incremented
    db.refresh(question)
    assert question.usage_count == 1
    
    # Check question_usage_history has a row
    usage = db.query(QuestionUsageHistory).filter_by(question_id=question.id).first()
    assert usage is not None
    assert usage.session_type == "interview"
    assert usage.was_evaluated is False
    
    # Check skill_coverage was updated
    coverage = db.query(SkillCoverage).filter_by(skill="Python", topic="Async", difficulty_level=3).first()
    assert coverage is not None
    assert coverage.used_questions == 1
    
    # Second call should return False (idempotent) - same candidate/question/session
    result2 = question_bank_service.record_question_usage(
        db=db,
        question_id=question.id,
        session_id=session_id,
        candidate_id=candidate_id,
    )
    assert result2 is False
    
    # usage_count should still be 1
    db.refresh(question)
    assert question.usage_count == 1
    
    print("✅ test_record_question_usage_when_question_served PASSED")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
