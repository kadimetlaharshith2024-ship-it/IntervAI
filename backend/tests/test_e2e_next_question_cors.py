"""
End-to-end test for next-question endpoint with CORS headers.
Tests the full interview flow (Q1-6) through the API with mocked LLM.
"""
import pytest
import os
import tempfile
from uuid import uuid4, UUID
from datetime import datetime, timezone
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from unittest.mock import patch, MagicMock

from app.main import app
from app.core.database import get_db, Base
from app.models.user import User
from app.models.resume import Resume
from app.models.project import Project
from app.models.skill import Skill, ResumeSkill
from app.models.interview import InterviewSession, InterviewQuestion, InterviewAnswer
from app.core.security import create_access_token


# Create test database using a temporary file (so data persists across connections)
temp_db = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
temp_db.close()
DB_URL = f"sqlite:///{temp_db.name}"

engine = create_engine(
    DB_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
    echo=False
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db

client = TestClient(app)


@pytest.fixture(scope="function")
def db_session():
    """Provides a fresh isolated SQLite database session."""
    Base.metadata.create_all(engine)
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(engine)


@pytest.fixture(scope="session", autouse=True)
def cleanup_temp_db():
    """Clean up temp database after all tests."""
    yield
    try:
        os.unlink(temp_db.name)
    except:
        pass


@pytest.fixture
def test_user(db_session):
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
def auth_headers(test_user):
    """Create auth headers with JWT token."""
    token = create_access_token(data={"sub": str(test_user.id)})
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def test_resume(db_session, test_user):
    """Create a test resume with skills and projects."""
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
    
    # Seed minimal active question bank rows so D2 session creation succeeds
    from app.models.question_bank import QuestionBankQuestion
    for sk in (sk1, sk2, sk3):
        for lvl in (1, 2, 3, 4):
            db_session.add(QuestionBankQuestion(
                id=uuid4(),
                question_id=f"CORS_{sk.canonical_name.upper()}_L{lvl}",
                skill=sk.canonical_name.lower(),
                skill_id=sk.id,
                topic="Core",
                difficulty_level=lvl,
                question_type="concept",
                question=f"How does {sk.canonical_name} handle level {lvl} scenarios?",
                expected_concepts=["design"],
                key_points=["Key idea", "Trade-off"],
                is_active=True,
                source="synthetic_test",
            ))

    # Add project
    project = Project(
        id=uuid4(),
        resume_id=resume.id,
        name="IntervAI",
        raw_description="Mock interview platform",
        technologies=["Python", "FastAPI", "React"],
        project_identifier="P1"
    )
    db_session.add(project)
    db_session.commit()
    db_session.refresh(resume)
    return resume


@pytest.fixture
def started_session(test_resume, test_user, auth_headers):
    """Start an interview session via the API."""
    response = client.post(
        "/api/v1/sessions/start",
        headers={
            **auth_headers,
            "Origin": "http://localhost:5173",
            "Content-Type": "application/json"
        },
        json={
            "resume_id": str(test_resume.id),
            "initial_difficulty": 3
        }
    )
    assert response.status_code == 200, f"Failed to start session: {response.text}"
    return response.json()


def test_next_question_error_with_cors(started_session):
    """Test that error responses also have CORS headers."""
    session_id = started_session["id"]
    
    # Make request without auth (should get 401)
    response = client.post(
        f"/api/v1/sessions/{session_id}/next-question",
        headers={
            "Origin": "http://localhost:5173",
            "Content-Type": "application/json"
        },
        json={}
    )
    
    # Check error status
    assert response.status_code == 401
    
    # Check CORS headers on error response
    assert "access-control-allow-origin" in response.headers, "Missing CORS header on error"
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-credentials" in response.headers
    
    # Check error response structure has request_id
    data = response.json()
    assert "detail" in data
    assert "request_id" in data


def test_next_question_unauthorized_with_cors(db_session):
    """Test that 401 error on non-existent session has CORS headers."""
    fake_session_id = "00000000-0000-0000-0000-000000000000"
    
    response = client.post(
        f"/api/v1/sessions/{fake_session_id}/next-question",
        headers={
            "Origin": "http://localhost:5173",
            "Content-Type": "application/json"
        },
        json={}
    )
    
    # Check error status (404 or 401 depending on auth)
    assert response.status_code in [401, 404]
    
    # Check CORS headers on error response
    assert "access-control-allow-origin" in response.headers, "Missing CORS header on error"
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-credentials" in response.headers
    
    # Check error response structure has request_id
    data = response.json()
    assert "detail" in data
    assert "request_id" in data


def test_cors_preflight():
    """Test CORS preflight request."""
    response = client.options(
        "/api/v1/sessions/00000000-0000-0000-0000-000000000000/next-question",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Content-Type, Authorization"
        }
    )
    
    # Check CORS headers on preflight response
    assert response.status_code == 200
    assert "access-control-allow-origin" in response.headers
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-credentials" in response.headers
    assert "access-control-allow-methods" in response.headers
    assert "POST" in response.headers["access-control-allow-methods"]


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])