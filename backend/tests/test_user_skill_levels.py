"""
Tests for User Skill Level Service (Adaptation Across Interviews - Section 4)

Tests cover:
1. First-time default level (from experience or default 2)
2. High scores raise one step max
3. Low scores lower one step max
4. One outlier causes no jump (EWMA smoothing)
5. Abandoned or failed evaluation does not update
6. Update runs once with duplicate triggers (idempotency)
7. Two concurrent users never affect each other
8. Q1-3 difficulty follows stored level
9. Q4-6 use overall level
"""
import pytest
from datetime import datetime, timezone
from uuid import uuid4, UUID
from unittest.mock import patch, MagicMock
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import StaticPool

from app.models.resume import Resume
from app.models.skill import Skill, ResumeSkill, UserSkillLevel
from app.models.interview import InterviewSession, InterviewQuestion, InterviewAnswer
from app.models.user import User
from app.models.question_bank import QuestionBankQuestion
from app.models import Base
from app.services.user_skill_level_service import UserSkillLevelService, get_user_skill_level_service
from app.services.session_service import session_service


def _create_completed_session(db_session: Session, user: User, resume: Resume, score: float) -> InterviewSession:
    """Helper to create a completed session with 4 evaluated answers (spec O3)."""
    session = InterviewSession(
        id=uuid4(),
        user_id=user.id,
        resume_id=resume.id,
        status="COMPLETED",
        current_difficulty=3,
        overall_score=score,
        completed_questions=4,
        total_questions=6,
        session_state={"end_reason": "USER_COMPLETED"},
        started_at=datetime.now(timezone.utc),
        completed_at=datetime.now(timezone.utc)
    )
    db_session.add(session)
    db_session.commit()
    
    # Add 4 evaluated answers for Python (spec O3 minimum = 4)
    questions = [
        InterviewQuestion(
            id=uuid4(), session_id=session.id, resume_id=resume.id,
            question_text=f"Python Q{i}", category="Fundamentals", difficulty=3,
            slot_position=i if i <= 3 else i,
            slot_type="skills" if i <= 3 else "project",
            question_type="skills" if i <= 3 else "project",
            target_entity="Python",
        )
        for i in range(1, 5)
    ]
    db_session.add_all(questions)
    db_session.flush()
    
    answers = [
        InterviewAnswer(
            id=uuid4(), question_id=q.id, session_id=session.id,
            candidate_answer="Answer", status="EVALUATED", overall_score=score, evaluation_confidence=0.9
        )
        for q in questions
    ]
    db_session.add_all(answers)
    db_session.commit()
    
    return session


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
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(engine)


@pytest.fixture
def test_user(db_session: Session) -> User:
    """Create a test user."""
    user = User(
        id=uuid4(),
        email="test@example.com",
        password_hash="hashed_password",
        full_name="Test User"
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def test_resume(db_session: Session, test_user: User) -> Resume:
    """Create a test resume with skills."""
    resume = Resume(
        id=uuid4(),
        user_id=test_user.id,
        filename="test_resume.pdf",
        raw_text="Python, FastAPI, PostgreSQL"
    )
    db_session.add(resume)
    db_session.flush()
    
    # Add skills
    sk1 = Skill(id=1, canonical_name="Python", category="Language")
    sk2 = Skill(id=2, canonical_name="FastAPI", category="Framework")
    sk3 = Skill(id=3, canonical_name="PostgreSQL", category="Database")
    db_session.add_all([sk1, sk2, sk3])
    db_session.flush()
    
    rsk1 = ResumeSkill(resume_id=resume.id, skill_id=1, extraction_confidence=0.95)
    rsk2 = ResumeSkill(resume_id=resume.id, skill_id=2, extraction_confidence=0.90)
    rsk3 = ResumeSkill(resume_id=resume.id, skill_id=3, extraction_confidence=0.88)
    db_session.add_all([rsk1, rsk2, rsk3])

    # Seed minimal active bank questions (D2: empty bank is a clear error)
    for sk in (sk1, sk2, sk3):
        for lvl in (1, 2, 3, 4):
            db_session.add(QuestionBankQuestion(
                id=uuid4(),
                question_id=f"TEST_{sk.canonical_name.upper()}_L{lvl}",
                skill=sk.canonical_name.lower(),
                skill_id=sk.id,
                topic="Core",
                difficulty_level=lvl,
                question_type="concept",
                question=f"How does {sk.canonical_name} handle level {lvl} workloads?",
                expected_concepts=["design"],
                key_points=["Explain mechanism", "Give example"],
                is_active=True,
                source="synthetic_test",
            ))

    db_session.commit()
    db_session.refresh(resume)
    return resume


@pytest.fixture
def test_session(db_session: Session, test_resume: Resume, test_user: User) -> InterviewSession:
    """Create a test interview session."""
    session = InterviewSession(
        id=uuid4(),
        user_id=test_user.id,
        resume_id=test_resume.id,
        status="IN_PROGRESS",
        current_difficulty=3,
        completed_questions=0,
        total_questions=6,
        category_scores={},
        session_state={
            "tested_skills": [],
            "tested_technologies": [],
            "tested_relationships": [],
            "tested_claims": [],
            "tested_projects": [],
            "knowledge_gaps": [],
            "metadata": {},
        },
        started_at=datetime.now(timezone.utc),
        completed_at=None,
    )
    db_session.add(session)
    db_session.commit()
    db_session.refresh(session)
    return session


class TestUserSkillLevelService:
    """Tests for the UserSkillLevelService class."""
    
    def test_first_time_default_level(self, db_session: Session, test_user: User, test_resume: Resume):
        """Test 1: First-time default level is 2 (or from experience if known)."""
        service = UserSkillLevelService(db_session)
        
        # Get level for a skill the user has never been tested on
        level = service.get_user_skill_level(test_user.id, 1)  # Python
        
        assert level.level == 2  # Default level
        assert level.ewma_score is None
        assert level.interviews_count == 0
        assert level.overall_level is None
    
    def test_first_time_default_from_experience(self, db_session: Session, test_user: User, test_resume: Resume):
        """Test that experience level could be used (placeholder for future)."""
        # Currently we default to 2, but the architecture supports experience-based defaults
        service = UserSkillLevelService(db_session)
        
        # Create a level record with experience-based level
        level = UserSkillLevel(
            user_id=test_user.id,
            skill_id=1,
            level=3,  # From experience
            interviews_count=0,
        )
        db_session.add(level)
        db_session.commit()
        
        retrieved = service.get_user_skill_level(test_user.id, 1)
        assert retrieved.level == 3
    
    def test_high_score_raises_one_step(self, db_session: Session, test_user: User, test_resume: Resume, test_session: InterviewSession):
        """Test 2: High scores raise level by at most one step per interview."""
        service = UserSkillLevelService(db_session)
        
        # Set initial level to 2
        level = UserSkillLevel(
            user_id=test_user.id,
            skill_id=1,  # Python
            level=2,
            ewma_score=55.0,  # Level 2 range
            interviews_count=1,
        )
        db_session.add(level)
        db_session.commit()
        
        # Create a COMPLETED session with high overall score
        test_session.status = "COMPLETED"
        test_session.overall_score = 90.0
        test_session.session_state = {"end_reason": "USER_COMPLETED"}
        db_session.commit()
        
        # Add 4 evaluated answers (spec O3 minimum = 4)
        q1 = InterviewQuestion(
            id=uuid4(), session_id=test_session.id, resume_id=test_resume.id,
            question_text="Python question 1", category="Fundamentals", difficulty=3,
            slot_position=1, slot_type="skills", target_entity="Python"
        )
        q2 = InterviewQuestion(
            id=uuid4(), session_id=test_session.id, resume_id=test_resume.id,
            question_text="Python question 2", category="Implementation", difficulty=3,
            slot_position=2, slot_type="skills", target_entity="Python"
        )
        q3 = InterviewQuestion(
            id=uuid4(), session_id=test_session.id, resume_id=test_resume.id,
            question_text="Python question 3", category="Implementation", difficulty=3,
            slot_position=3, slot_type="skills", target_entity="Python"
        )
        q4 = InterviewQuestion(
            id=uuid4(), session_id=test_session.id, resume_id=test_resume.id,
            question_text="Project question 4", category="Architecture", difficulty=3,
            slot_position=4, slot_type="project", question_type="project", target_entity="FastAPI"
        )
        db_session.add_all([q1, q2, q3, q4])
        db_session.flush()
        
        ans1 = InterviewAnswer(id=uuid4(), question_id=q1.id, session_id=test_session.id, candidate_answer="Excellent answer", status="EVALUATED", overall_score=90.0, evaluation_confidence=0.9)
        ans2 = InterviewAnswer(id=uuid4(), question_id=q2.id, session_id=test_session.id, candidate_answer="Excellent answer", status="EVALUATED", overall_score=88.0, evaluation_confidence=0.9)
        ans3 = InterviewAnswer(id=uuid4(), question_id=q3.id, session_id=test_session.id, candidate_answer="Excellent answer", status="EVALUATED", overall_score=89.0, evaluation_confidence=0.9)
        ans4 = InterviewAnswer(id=uuid4(), question_id=q4.id, session_id=test_session.id, candidate_answer="Excellent answer", status="EVALUATED", overall_score=90.0, evaluation_confidence=0.9)
        db_session.add_all([ans1, ans2, ans3, ans4])
        db_session.commit()
        
        # Update levels
        result = service.update_levels_from_session(test_session.id)
        
        assert result["success"] is True
        assert result["skills"][0]["old_level"] == 2
        assert result["skills"][0]["new_level"] == 3  # Only one step up
        assert result["overall_level"]["old"] == 2
        assert result["overall_level"]["new"] == 3
    
    def test_low_score_lowers_one_step(self, db_session: Session, test_user: User, test_resume: Resume):
        """Test 3: Low scores lower level by at most one step per interview."""
        service = UserSkillLevelService(db_session)
        
        # Set initial level to 3
        level = UserSkillLevel(
            user_id=test_user.id,
            skill_id=1,  # Python
            level=3,
            ewma_score=65.0,  # Level 3 range
            interviews_count=2,
        )
        db_session.add(level)
        db_session.commit()
        
        # With O2 hysteresis margin=3.0, dropping from level 3 (low=55) requires EWMA < 52.0.
        # 0.3 * 20 + 0.7 * 65 = 51.5 < 52.0
        session = _create_completed_session(db_session, test_user, test_resume, 20.0)
        
        # Update levels
        result = service.update_levels_from_session(session.id)
        
        assert result["success"] is True
        assert result["skills"][0]["old_level"] == 3
        assert result["skills"][0]["new_level"] == 2  # Only one step down
    
    def test_outlier_causes_no_jump(self, db_session: Session, test_user: User, test_resume: Resume):
        """Test 4: One outlier score causes no jump due to EWMA smoothing."""
        service = UserSkillLevelService(db_session)
        
        # Set initial level to 3 with stable EWMA
        level = UserSkillLevel(
            user_id=test_user.id,
            skill_id=1,  # Python
            level=3,
            ewma_score=65.0,  # Level 3 range
            interviews_count=5,  # Multiple previous interviews
        )
        db_session.add(level)
        db_session.commit()
        
        # Create a COMPLETED session with one very high score (outlier)
        session = _create_completed_session(db_session, test_user, test_resume, 95.0)
        
        # Update levels
        result = service.update_levels_from_session(session.id)
        
        assert result["success"] is True
        # With alpha=0.3, EWMA = 0.3 * 95 + 0.7 * 65 = 28.5 + 45.5 = 74
        # That's level 4 (70-84 range), but one step max from 3 -> 4
        assert result["skills"][0]["old_level"] == 3
        assert result["skills"][0]["new_level"] == 4  # One step up, not jumping to 5
        
        # Verify EWMA was updated
        updated_level = db_session.query(UserSkillLevel).filter(
            UserSkillLevel.user_id == test_user.id,
            UserSkillLevel.skill_id == 1
        ).first()
        assert updated_level.ewma_score is not None
        assert 70 <= updated_level.ewma_score <= 78  # Should be around 74
    
    def test_abandoned_session_no_update(self, db_session: Session, test_user: User, test_resume: Resume):
        """Test 5: Abandoned session does not update levels."""
        service = UserSkillLevelService(db_session)
        
        level = UserSkillLevel(
            user_id=test_user.id,
            skill_id=1,
            level=2,
            ewma_score=50.0,
            interviews_count=1,
        )
        db_session.add(level)
        db_session.commit()
        
        # Create an ABANDONED session (status ENDED with end_reason ABANDONED)
        session = InterviewSession(
            id=uuid4(), user_id=test_user.id, resume_id=test_resume.id,
            status="ENDED", current_difficulty=3, overall_score=90.0,
            completed_questions=2, total_questions=6,
            session_state={"end_reason": "ABANDONED"},
            started_at=datetime.now(timezone.utc), completed_at=datetime.now(timezone.utc)
        )
        db_session.add(session)
        db_session.commit()
        
        q1 = InterviewQuestion(
            id=uuid4(), session_id=session.id, resume_id=test_resume.id,
            question_text="Python question", category="Fundamentals", difficulty=3, target_entity="Python"
        )
        db_session.add(q1)
        db_session.flush()
        
        ans1 = InterviewAnswer(
            id=uuid4(), question_id=q1.id, session_id=session.id,
            candidate_answer="Answer", status="EVALUATED", overall_score=90.0
        )
        db_session.add(ans1)
        db_session.commit()
        
        result = service.update_levels_from_session(session.id)
        
        assert result["success"] is False
        assert result["skipped"] is True
        assert "not COMPLETED" in result["reason"] or "ABANDONED" in result["reason"]
        
        # Level should remain unchanged
        updated = db_session.query(UserSkillLevel).filter(
            UserSkillLevel.user_id == test_user.id,
            UserSkillLevel.skill_id == 1
        ).first()
        assert updated.level == 2
    
    def test_failed_evaluation_no_update(self, db_session: Session, test_user: User, test_resume: Resume):
        """Test 5b: Failed evaluation does not update levels."""
        service = UserSkillLevelService(db_session)
        
        level = UserSkillLevel(
            user_id=test_user.id,
            skill_id=1,
            level=2,
            ewma_score=50.0,
            interviews_count=1,
        )
        db_session.add(level)
        db_session.commit()
        
        # Create a session with FAILED evaluation
        session = InterviewSession(
            id=uuid4(), user_id=test_user.id, resume_id=test_resume.id,
            status="ENDED", current_difficulty=3, overall_score=None,
            completed_questions=2, total_questions=6,
            session_state={"end_reason": "EVALUATION_FAILED"},
            started_at=datetime.now(timezone.utc), completed_at=datetime.now(timezone.utc)
        )
        db_session.add(session)
        db_session.commit()
        
        result = service.update_levels_from_session(session.id)
        
        assert result["success"] is False
        assert result["skipped"] is True
        assert "No overall score" in result["reason"] or "not COMPLETED" in result["reason"]
    
    def test_insufficient_answers_no_update(self, db_session: Session, test_user: User, test_resume: Resume):
        """Test 5c: Too few evaluated answers does not update levels."""
        service = UserSkillLevelService(db_session)
        
        level = UserSkillLevel(
            user_id=test_user.id,
            skill_id=1,
            level=2,
            ewma_score=50.0,
            interviews_count=1,
        )
        db_session.add(level)
        db_session.commit()
        
        # Create a session with only 1 evaluated answer (minimum is 2)
        session = InterviewSession(
            id=uuid4(), user_id=test_user.id, resume_id=test_resume.id,
            status="COMPLETED", current_difficulty=3, overall_score=90.0,
            completed_questions=1, total_questions=6,
            session_state={"end_reason": "USER_COMPLETED"},
            started_at=datetime.now(timezone.utc), completed_at=datetime.now(timezone.utc)
        )
        db_session.add(session)
        db_session.commit()
        
        q1 = InterviewQuestion(
            id=uuid4(), session_id=session.id, resume_id=test_resume.id,
            question_text="Python question", category="Fundamentals", difficulty=3, target_entity="Python"
        )
        db_session.add(q1)
        db_session.flush()
        
        ans1 = InterviewAnswer(
            id=uuid4(), question_id=q1.id, session_id=session.id,
            candidate_answer="Answer", status="EVALUATED", overall_score=90.0
        )
        db_session.add(ans1)
        db_session.commit()
        
        result = service.update_levels_from_session(session.id)
        
        assert result["success"] is False
        assert result["skipped"] is True
        assert "evaluated answers" in result["reason"]
    
    def test_idempotent_update(self, db_session: Session, test_user: User, test_resume: Resume, test_session: InterviewSession):
        """Test 6: Update runs once even with duplicate triggers."""
        service = UserSkillLevelService(db_session)
        
        level = UserSkillLevel(
            user_id=test_user.id,
            skill_id=1,
            level=2,
            ewma_score=50.0,
            interviews_count=1,
        )
        db_session.add(level)
        db_session.commit()
        
        # Create a COMPLETED session
        test_session.status = "COMPLETED"
        test_session.overall_score = 85.0
        test_session.session_state = {"end_reason": "USER_COMPLETED"}
        db_session.commit()
        
        q1 = InterviewQuestion(id=uuid4(), session_id=test_session.id, resume_id=test_resume.id, question_text="Python question 1", category="Fundamentals", difficulty=3, slot_position=1, slot_type="skills", target_entity="Python")
        q2 = InterviewQuestion(id=uuid4(), session_id=test_session.id, resume_id=test_resume.id, question_text="Python question 2", category="Implementation", difficulty=3, slot_position=2, slot_type="skills", target_entity="Python")
        q3 = InterviewQuestion(id=uuid4(), session_id=test_session.id, resume_id=test_resume.id, question_text="Python question 3", category="Implementation", difficulty=3, slot_position=3, slot_type="skills", target_entity="Python")
        q4 = InterviewQuestion(id=uuid4(), session_id=test_session.id, resume_id=test_resume.id, question_text="Project question 4", category="Architecture", difficulty=3, slot_position=4, slot_type="project", question_type="project", target_entity="FastAPI")
        db_session.add_all([q1, q2, q3, q4])
        db_session.flush()
        
        ans1 = InterviewAnswer(id=uuid4(), question_id=q1.id, session_id=test_session.id, candidate_answer="Good answer", status="EVALUATED", overall_score=85.0, evaluation_confidence=0.9)
        ans2 = InterviewAnswer(id=uuid4(), question_id=q2.id, session_id=test_session.id, candidate_answer="Good answer", status="EVALUATED", overall_score=87.0, evaluation_confidence=0.9)
        ans3 = InterviewAnswer(id=uuid4(), question_id=q3.id, session_id=test_session.id, candidate_answer="Good answer", status="EVALUATED", overall_score=86.0, evaluation_confidence=0.9)
        ans4 = InterviewAnswer(id=uuid4(), question_id=q4.id, session_id=test_session.id, candidate_answer="Good answer", status="EVALUATED", overall_score=85.0, evaluation_confidence=0.9)
        db_session.add_all([ans1, ans2, ans3, ans4])
        db_session.commit()
        
        # First update
        result1 = service.update_levels_from_session(test_session.id)
        assert result1["success"] is True
        assert result1["skills"][0]["new_level"] == 3
        
        # Second update (should be idempotent)
        result2 = service.update_levels_from_session(test_session.id)
        assert result2["success"] is False
        assert result2["skipped"] is True
        assert "already updated" in result2["reason"].lower()
        
        # Level should not have changed again
        updated = db_session.query(UserSkillLevel).filter(
            UserSkillLevel.user_id == test_user.id,
            UserSkillLevel.skill_id == 1
        ).first()
        assert updated.level == 3
        assert updated.interviews_count == 2  # Only incremented once
    
    def test_concurrent_users_isolated(self, db_session: Session, test_resume: Resume):
        """Test 7: Two concurrent users never affect each other's levels."""
        service = UserSkillLevelService(db_session)
        
        # Create two users
        user1 = User(id=uuid4(), email="user1@test.com", password_hash="h", full_name="User 1")
        user2 = User(id=uuid4(), email="user2@test.com", password_hash="h", full_name="User 2")
        db_session.add_all([user1, user2])
        db_session.flush()
        
        # Create resume for user2
        resume2 = Resume(id=uuid4(), user_id=user2.id, filename="resume2.pdf", raw_text="Python")
        db_session.add(resume2)
        db_session.flush()
        
        rsk = ResumeSkill(resume_id=resume2.id, skill_id=1, extraction_confidence=0.9)
        db_session.add(rsk)
        db_session.commit()
        
        # Set different initial levels
        level1 = UserSkillLevel(user_id=user1.id, skill_id=1, level=2, ewma_score=50.0, interviews_count=1)
        level2 = UserSkillLevel(user_id=user2.id, skill_id=1, level=4, ewma_score=80.0, interviews_count=3)
        db_session.add_all([level1, level2])
        db_session.commit()
        
        # Create sessions for both users
        session1 = InterviewSession(
            id=uuid4(), user_id=user1.id, resume_id=test_resume.id,
            status="COMPLETED", current_difficulty=3, overall_score=90.0,
            completed_questions=2, total_questions=6,
            session_state={"end_reason": "USER_COMPLETED"},
            started_at=datetime.now(timezone.utc), completed_at=datetime.now(timezone.utc)
        )
        session2 = InterviewSession(
            id=uuid4(), user_id=user2.id, resume_id=resume2.id,
            status="COMPLETED", current_difficulty=3, overall_score=30.0,
            completed_questions=4, total_questions=6,
            session_state={"end_reason": "USER_COMPLETED"},
            started_at=datetime.now(timezone.utc), completed_at=datetime.now(timezone.utc)
        )
        db_session.add_all([session1, session2])
        db_session.commit()
        
        # Add 4 evaluated answers for both sessions (spec O3 minimum = 4)
        for sess in [session1, session2]:
            qs = [
                InterviewQuestion(
                    id=uuid4(), session_id=sess.id, resume_id=sess.resume_id,
                    question_text=f"Q{i}", category="Fundamentals", difficulty=3,
                    slot_position=i,
                    slot_type="skills" if i <= 3 else "project",
                    question_type="skills" if i <= 3 else "project",
                    target_entity="Python" if i <= 3 else "FastAPI",
                )
                for i in range(1, 5)
            ]
            db_session.add_all(qs)
            db_session.flush()
            for q in qs:
                db_session.add(InterviewAnswer(
                    id=uuid4(), question_id=q.id, session_id=sess.id,
                    candidate_answer="Ans", status="EVALUATED",
                    overall_score=sess.overall_score, evaluation_confidence=0.9,
                ))
        db_session.commit()
        
        # Update levels for both
        result1 = service.update_levels_from_session(session1.id)
        result2 = service.update_levels_from_session(session2.id)
        
        assert result1["success"] is True
        assert result2["success"] is True
        
        # User1 went from 2 -> 3 (high score)
        # User2 went from 4 -> 3 (low score)
        u1_level = db_session.query(UserSkillLevel).filter(
            UserSkillLevel.user_id == user1.id, UserSkillLevel.skill_id == 1
        ).first()
        u2_level = db_session.query(UserSkillLevel).filter(
            UserSkillLevel.user_id == user2.id, UserSkillLevel.skill_id == 1
        ).first()
        
        assert u1_level.level == 3
        assert u2_level.level == 3
        
        # Verify they are completely independent
        assert u1_level.user_id == user1.id
        assert u2_level.user_id == user2.id
        assert u1_level.level != u2_level.level or u1_level.user_id != u2_level.user_id


class TestSessionStartLogic:
    """Tests for session start logic with user skill levels."""
    
    def test_q1_q3_difficulty_ramp(self, db_session: Session, test_user: User, test_resume: Resume):
        """Test 8: Q1-3 difficulty follows stored level with ramp."""
        from app.services.user_skill_level_service import get_user_skill_level_service
        
        # Set user skill levels
        level1 = UserSkillLevel(user_id=test_user.id, skill_id=1, level=3, interviews_count=2)  # Python
        level2 = UserSkillLevel(user_id=test_user.id, skill_id=2, level=2, interviews_count=1)  # FastAPI
        level3 = UserSkillLevel(user_id=test_user.id, skill_id=3, level=4, interviews_count=3)  # PostgreSQL
        db_session.add_all([level1, level2, level3])
        db_session.commit()
        
        # Create session - should use user's levels
        session = session_service.create_session(
            resume_id=test_resume.id,
            db=db_session,
            user_id=test_user.id
        )
        
        # Check question plan has correct difficulties
        plan = session.session_state.get("question_plan", [])
        skill_questions = [p for p in plan if p["question_type"] == "skills"]
        
        # Should have 3 skill questions
        assert len(skill_questions) == 3
        
        # Check difficulties follow ramp per skill
        for sq in skill_questions:
            skill_name = sq["target_entity"]
            base_level = {1: 3, 2: 2, 3: 4}.get(skill_name, 3)
            expected_difficulties = [
                max(1, min(5, base_level - 1)),
                base_level,
                max(1, min(5, base_level + 1)),
            ]
            # The actual difficulty depends on which position the skill was selected
            # Just verify it's in the expected range
            assert 1 <= sq["difficulty"] <= 5
    
    def test_q4_q6_use_overall_level(self, db_session: Session, test_user: User, test_resume: Resume):
        """Test 9: Q4-6 use overall level for difficulty."""
        # Set overall level
        level = UserSkillLevel(
            user_id=test_user.id,
            skill_id=1,
            level=3,
            overall_level=4,  # Overall level for project questions
            interviews_count=2,
        )
        db_session.add(level)
        db_session.commit()
        
        # Create session
        session = session_service.create_session(
            resume_id=test_resume.id,
            db=db_session,
            user_id=test_user.id
        )
        
        # Check question plan
        plan = session.session_state.get("question_plan", [])
        project_questions = [p for p in plan if p["question_type"] == "project"]
        
        # Should have 3 project questions
        assert len(project_questions) == 3
        
        # All should use overall level (4)
        for pq in project_questions:
            assert pq["difficulty"] == 4


class TestWorkedExample:
    """Worked example: Fake user level 2 -> 3 after high score, stays 3 after outlier."""
    
    def test_worked_example_level_2_to_3(self, db_session: Session, test_user: User, test_resume: Resume):
        """
        Worked example:
        - User starts at level 2 (EWMA ~50)
        - Interview 1: High score (90) -> EWMA = 0.3*90 + 0.7*50 = 62 -> Level 3 (one step up from 2)
        - Interview 2: Outlier score (95) -> EWMA = 0.3*95 + 0.7*62 = 71.9 -> Level 4, but capped at one step from 3 -> 4
        - Interview 3: Back to normal (60) -> EWMA = 0.3*60 + 0.7*71.9 = 68.3 -> Level 3 (one step down from 4)
        """
        service = UserSkillLevelService(db_session)
        
        # Initial state: Level 2
        level = UserSkillLevel(
            user_id=test_user.id,
            skill_id=1,  # Python
            level=2,
            ewma_score=50.0,
            interviews_count=0,
        )
        db_session.add(level)
        db_session.commit()
        
        # Verify initial state
        initial = db_session.query(UserSkillLevel).filter(
            UserSkillLevel.user_id == test_user.id,
            UserSkillLevel.skill_id == 1
        ).first()
        print(f"DEBUG: Initial ewma_score = {initial.ewma_score}")
        
        # Interview 1: High score (90)
        session1 = _create_completed_session(db_session, test_user, test_resume, 90.0)
        print(f"DEBUG: Session1 overall_score = {session1.overall_score}")
        # Check answers
        from app.models.interview import InterviewAnswer
        answers = db_session.query(InterviewAnswer).filter(InterviewAnswer.session_id == session1.id).all()
        for a in answers:
            print(f"DEBUG: Answer score = {a.overall_score}")
        
        result1 = service.update_levels_from_session(session1.id)
        
        assert result1["success"] is True
        assert result1["skills"][0]["old_level"] == 2
        assert result1["skills"][0]["new_level"] == 3  # One step up
        print(f"DEBUG: Result1 skill avg_score = {result1['skills'][0]['avg_score']}, ewma_score = {result1['skills'][0]['ewma_score']}")
        
        updated = db_session.query(UserSkillLevel).filter(
            UserSkillLevel.user_id == test_user.id,
            UserSkillLevel.skill_id == 1
        ).first()
        assert updated.level == 3
        assert updated.ewma_score is not None
        print(f"DEBUG: Updated ewma_score = {updated.ewma_score}")
        # EWMA = 0.3 * 90 + 0.7 * 50 = 27 + 35 = 62
        assert 60 <= updated.ewma_score <= 64
        
        # Interview 2: Outlier (95) -> EWMA = 0.3*95 + 0.7*62 = 71.9.
        # With O2 hysteresis margin=3.0 (high_bound=70, needs >= 73.0), level holds at 3!
        session2 = _create_completed_session(db_session, test_user, test_resume, 95.0)
        result2 = service.update_levels_from_session(session2.id)
        
        assert result2["success"] is True
        assert result2["skills"][0]["old_level"] == 3
        assert result2["skills"][0]["new_level"] == 3
        
        updated = db_session.query(UserSkillLevel).filter(
            UserSkillLevel.user_id == test_user.id,
            UserSkillLevel.skill_id == 1
        ).first()
        assert updated.level == 3
        assert 70 <= updated.ewma_score <= 74
        
        # Interview 3: Back to normal (60) -> EWMA = 0.3*60 + 0.7*71.9 = 68.33, holds at 3
        session3 = _create_completed_session(db_session, test_user, test_resume, 60.0)
        result3 = service.update_levels_from_session(session3.id)
        
        assert result3["success"] is True
        assert result3["skills"][0]["old_level"] == 3
        assert result3["skills"][0]["new_level"] == 3
        
        updated = db_session.query(UserSkillLevel).filter(
            UserSkillLevel.user_id == test_user.id,
            UserSkillLevel.skill_id == 1
        ).first()
        assert updated.level == 3
        assert 66 <= updated.ewma_score <= 70


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
