import pytest
from uuid import uuid4
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import StaticPool
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.types import ARRAY

# Register SQLite ARRAY compatibility for in-memory testing
compiles(ARRAY, "sqlite")(lambda type_, compiler, **kw: "JSON")

from app.models.user import User
from app.models.resume import Resume
from app.models.interview import Base, InterviewSession, InterviewQuestion, InterviewAnswer
from app.services.session_service import session_service
from app.services.adaptive_selection_service import adaptive_selection_engine
from app.schemas.adaptive_selection import (
    AdaptiveQuestionSelectionRequest,
    NextQuestionSelectionResult,
    AdaptiveStrategyType
)
from app.schemas.rag import QuestionGenerationResponse, QuestionOutputSchema
from app.core.database import get_db
from app.main import app


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture
def test_user(db_session: Session):
    user = User(
        id=uuid4(),
        email="test.candidate@example.com",
        password_hash="hashed_pwd_placeholder",
        full_name="Test Candidate"
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def other_user(db_session: Session):
    user = User(
        id=uuid4(),
        email="other.candidate@example.com",
        password_hash="hashed_pwd_placeholder",
        full_name="Other Candidate"
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def test_resume(db_session: Session, test_user: User):
    resume = Resume(
        id=uuid4(),
        user_id=test_user.id,
        filename="test_resume.pdf",
        raw_text="Experienced in Python, FastAPI, and PostgreSQL architecture."
    )
    db_session.add(resume)
    db_session.commit()
    db_session.refresh(resume)
    return resume


@pytest.fixture
def test_session(db_session: Session, test_user: User, test_resume: Resume):
    session = InterviewSession(
        id=uuid4(),
        user_id=test_user.id,
        resume_id=test_resume.id,
        status="IN_PROGRESS",
        current_difficulty=3,
        total_questions=0,
        completed_questions=0,
        session_state={"knowledge_state": {"topics": {}, "projects": {}, "relationships": [], "claims": [], "knowledge_gaps": []}}
    )
    db_session.add(session)
    db_session.commit()
    db_session.refresh(session)
    return session


def test_next_question_on_ended_session_raises_400(db_session: Session, test_session: InterviewSession, test_user):
    """
    Verifies Invariant 4: requests to advance or submit answers on a concluded/abandoned
    session raise HTTP 400 and never mutate state.
    """
    from fastapi import BackgroundTasks
    from app.models.question_bank import QuestionBankQuestion
    from app.models.skill import ResumeSkill, Skill
    from app.schemas.evaluation import AnswerSubmissionRequest
    from app.api.v1.endpoints.evaluation import submit_and_evaluate_answer

    sk = Skill(canonical_name="python", display_name="Python", category="Language", tier=1)
    db_session.add(sk)
    db_session.flush()
    db_session.add(ResumeSkill(resume_id=test_session.resume_id, skill_id=sk.id, extraction_confidence=0.95))
    for lvl in (1, 2, 3, 4):
        db_session.add(
            QuestionBankQuestion(
                id=uuid4(),
                question_id=f"P11_PY_L{lvl}_{uuid4().hex[:6]}",
                skill="python",
                skill_id=sk.id,
                topic="Core",
                difficulty_level=lvl,
                question_type="concept",
                question=f"In Python, how does level {lvl} execution work?",
                expected_concepts=["python"],
                key_points=["Explain clearly"],
                is_active=True,
                source="synthetic_test",
            )
        )
    db_session.commit()

    fixed_sess = session_service.create_session(
        resume_id=test_session.resume_id,
        db=db_session,
        initial_difficulty=2,
        user_id=test_session.user_id,
    )
    q1 = (
        db_session.query(InterviewQuestion)
        .filter(InterviewQuestion.session_id == fixed_sess.id, InterviewQuestion.slot_position == 1)
        .first()
    )
    assert q1 is not None

    session_service.end_interview(session_id=fixed_sess.id, db=db_session, reason="USER_COMPLETED")
    db_session.refresh(fixed_sess)
    assert fixed_sess.status == "ABANDONED"

    with pytest.raises(HTTPException) as exc_info:
        session_service.select_and_generate_next_question(
            session_id=fixed_sess.id,
            db=db_session,
            request_override=AdaptiveQuestionSelectionRequest(),
        )
    assert exc_info.value.status_code == 400
    assert "ABANDONED" in exc_info.value.detail

    with pytest.raises(HTTPException) as submit_exc:
        submit_and_evaluate_answer(
            request=AnswerSubmissionRequest(
                session_id=fixed_sess.id,
                question_id=q1.id,
                candidate_answer="Attempt after session ended.",
            ),
            background_tasks=BackgroundTasks(),
            db=db_session,
            current_user=test_user,
        )
    assert submit_exc.value.status_code == 400
    assert "ABANDONED" in submit_exc.value.detail


def test_session_ownership_enforcement(db_session: Session, test_session: InterviewSession, other_user: User):
    """
    Verifies that verifying access for a user who does not own the session raises 403 Forbidden.
    """
    from app.api.v1.endpoints.sessions import verify_session_access

    with pytest.raises(HTTPException) as exc_info:
        verify_session_access(
            session_id=test_session.id,
            db=db_session,
            current_user=other_user
        )

    assert exc_info.value.status_code == 403
    assert "Forbidden" in exc_info.value.detail or "not authorized" in exc_info.value.detail


def test_session_not_found_returns_404(db_session: Session, test_user: User):
    """
    Verifies that verifying access for a non-existent session UUID raises 404 Not Found.
    """
    from app.api.v1.endpoints.sessions import verify_session_access

    missing_id = uuid4()
    with pytest.raises(HTTPException) as exc_info:
        verify_session_access(
            session_id=missing_id,
            db=db_session,
            current_user=test_user
        )

    assert exc_info.value.status_code == 404
    assert "not found" in exc_info.value.detail.lower()
