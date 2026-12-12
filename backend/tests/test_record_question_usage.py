import pytest
from uuid import uuid4
from app.services.question_bank_service import question_bank_service
from app.models.question_bank import QuestionBankQuestion, QuestionUsageHistory, SkillCoverage
from app.models.interview import InterviewSession, InterviewQuestion
from app.models.skill import Skill, ResumeSkill
from app.models.resume import Resume
from app.models.skill import Skill, ResumeSkill
from app.models.resume import Resume
from app.core.database import SessionLocal
import uuid

def test_record_question_usage_when_question_served(db_session):
    """
    Test that record_question_usage is called when a question is served,
    and that it:
    1. Inserts a row into question_usage_history
    2. Increments usage_count on the question
    3. Updates skill_coverage.used_questions
    """
    db = SessionLocal()
    
    # Create a test question
    from app.models.question_bank import QuestionBankQuestion
    from app.models.skill import Skill, ResumeSkill
    from app.models.resume import Resume
    from app.models.skill import Skill, ResumeSkill
    from app.models.resume import Resume
    from uuid import uuid4
    
    # Create test data
    resume = Resume(
        id=uuid.uuid4(),
        filename="test_resume.pdf",
        raw_text="SKILLS: Python\nPROJECTS:\nTestProject: Python, FastAPI"
    )
    db = SessionLocal()
    db.add(resume)
    db.flush()
    
    skill = Skill(name="Python", category="Programming Language")
    db.add(skill)
    db.flush()
    
    db.add(ResumeSkill(resume_id=resume.id, skill_id=skill.id, extraction_confidence=0.9))
    db.commit()
    
    question = QuestionBankQuestion(
        id=uuid.uuid4(),
        skill="Python",
        topic="Async",
        difficulty_level=3,
        question_type="Conceptual",
        question="What is async/await in Python?",
        expected_concepts=["async", "await", "event loop"],
        evaluation_rubric={},
        is_active=True,
        evidence_text="Python async/await usage"
    )
    db.add(question)
    db.commit()
    
    # Check initial state
    q = db.query(type(question)).filter_by(id=question.id).first()
    assert q.usage_count == 0
    
    # Check skill_coverage is empty initially
    from app.models.question_bank import SkillCoverage
    cov = db.query(type(cov)).filter_by(skill="Python", topic="Async", difficulty_level=3).first()
    assert cov is None or cov.used_questions == 0
    
    # Call record_question_usage
    from app.services.question_bank_service import question_bank_service
    result = question_bank_service.record_question_usage(
        db=db,
        question_id=question.id,
        session_id=uuid.uuid4(),
        candidate_id=uuid.uuid4(),
    )
    
    # Should return True (newly recorded)
    assert result == True
    
    # Check usage_count incremented
    db.refresh(question)
    assert question.usage_count == 1
    
    # Check question_usage_history has a row
    from app.models.question_bank import QuestionUsageHistory
    usage = db.query(type(QuestionUsageHistory)).filter_by(question_id=question.id).first()
    assert usage is not None
    assert usage.session_type == "interview"
    assert usage.was_evaluated == False
    
    # Check skill_coverage was updated
    from app.models.question_bank import SkillCoverage
    coverage = db.query(type(cov)).filter_by(skill="Python", topic="Async", difficulty_level=3).first()
    assert coverage is not None
    assert coverage.used_questions == 1
    
    # Second call should return False (idempotent)
    result2 = question_bank_service.record_question_usage(
        db=db,
        question_id=question.id,
        session_id=question.id,  # same session
        candidate_id=uuid.uuid4(),
    )
    assert result2 == False
    
    # usage_count should still be 1
    db.refresh(question)
    assert question.usage_count == 1
    
    print("✅ test_record_question_usage_when_question_served PASSED")

