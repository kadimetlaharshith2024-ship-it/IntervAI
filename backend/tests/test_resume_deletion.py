from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import StaticPool
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.types import ARRAY

# Register SQLite ARRAY compatibility for in-memory testing
compiles(ARRAY, "sqlite")(lambda type_, compiler, **kw: "JSON")

from app.core.database import Base, get_db
from app.core.security import get_password_hash, create_access_token
from app.models.user import User
from app.models.resume import Resume
from app.models.skill import Skill, ResumeSkill
from app.models.relationship import Relationship
from app.models.rag import ResumeChunk, ResumeClaim, RetrievalTrace
from app.models.interview import InterviewSession, InterviewQuestion, InterviewAnswer
from app.services.rag.retrievers import resume_retrieval_cache, CachedResumeData
from app.main import app


@pytest.fixture(scope="function")
def test_db():
    """Provides an isolated in-memory SQLite database session."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        echo=False
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(engine)


@pytest.fixture
def client(test_db: Session):
    """TestClient configured with dependency overrides for the test DB."""
    def _override_get_db():
        try:
            yield test_db
        finally:
            pass

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def create_user(db: Session, email: str, password: str = "Password123!", full_name: str = "Test User") -> User:
    user = User(
        id=uuid4(),
        email=email.strip().lower(),
        password_hash=get_password_hash(password),
        full_name=full_name
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def auth_headers(user: User) -> dict:
    token = create_access_token(data={"sub": str(user.id), "email": user.email})
    return {"Authorization": f"Bearer {token}"}


def test_user_can_delete_own_resume_cascading(client: TestClient, test_db: Session):
    """
    Verifies that an authenticated user can delete their own resume and that all
    associated data (skills, relationships, chunks, claims, traces, sessions, questions,
    answers, and in-memory caches) are cleanly deleted.
    """
    user = create_user(test_db, "owner@example.com", full_name="Owner User")
    headers = auth_headers(user)

    # 1. Create Resume
    resume = Resume(
        id=uuid4(),
        user_id=user.id,
        filename="alice_lead_architect.pdf",
        raw_text="Experienced Software Architect in Distributed Systems, Python, and AWS."
    )
    test_db.add(resume)
    test_db.commit()

    # 2. Add Skill and ResumeSkill
    skill = Skill(canonical_name="Distributed Systems", category="Architecture")
    test_db.add(skill)
    test_db.commit()

    resume_skill = ResumeSkill(
        resume_id=resume.id,
        skill_id=skill.id,
        extraction_confidence=0.98
    )
    test_db.add(resume_skill)

    # 3. Add Knowledge Graph Relationship
    rel = Relationship(
        id=uuid4(),
        resume_id=resume.id,
        source_entity="Alice",
        relation_type="ARCHITECTED",
        target_entity="Payment Gateway",
        section="Experience",
        evidence_text="Architected low latency payment gateway handling 20k TPS."
    )
    test_db.add(rel)

    # 4. Add RAG Chunk, Claim, and Trace
    chunk = ResumeChunk(
        id=uuid4(),
        resume_id=resume.id,
        chunk_id=f"chunk-{resume.id}-001",
        section="Experience",
        project="Payment Gateway",
        chunk_text="Architected low latency payment gateway handling 20k TPS in Python and AWS.",
        embedding_model="all-MiniLM-L6-v2"
    )
    test_db.add(chunk)

    claim = ResumeClaim(
        id=uuid4(),
        resume_id=resume.id,
        claim_id=f"claim-{resume.id}-001",
        claim_text="Handled 20k TPS on Payment Gateway.",
        section="Experience",
        project="Payment Gateway",
        evidence_text="Architected low latency payment gateway handling 20k TPS.",
        status="VERIFIED"
    )
    test_db.add(claim)

    trace = RetrievalTrace(
        id=uuid4(),
        trace_id=f"trace-{uuid4()}",
        request_id=f"req-{uuid4()}",
        resume_id=resume.id,
        query_intent="Assess distributed architecture TPS scalability",
        retrieval_config={"top_k": 3},
        retrieval_scores={"chunk": 0.95},
        selected_evidence=[{"text": "20k TPS"}],
        final_context={"context": "test"},
        latencies_ms={"total": 45.2},
        validation_result={"status": "PASSED"}
    )
    test_db.add(trace)

    # 5. Add InterviewSession, Questions (Parent & Follow-up Child), and Answers
    session = InterviewSession(
        id=uuid4(),
        user_id=user.id,
        resume_id=resume.id,
        status="IN_PROGRESS",
        current_difficulty=3
    )
    test_db.add(session)
    test_db.commit()

    parent_q = InterviewQuestion(
        id=uuid4(),
        session_id=session.id,
        resume_id=resume.id,
        question_text="How did you architect the payment gateway for 20k TPS?",
        difficulty=4,
        category="Architecture",
        evidence_ids=["ev-1"],
        evidence_text="Architected 20k TPS gateway"
    )
    test_db.add(parent_q)
    test_db.commit()

    child_q = InterviewQuestion(
        id=uuid4(),
        session_id=session.id,
        resume_id=resume.id,
        parent_question_id=parent_q.id,
        question_text="What failover strategies did you implement during regional partitions?",
        difficulty=5,
        category="Architecture",
        evidence_ids=["ev-1"],
        evidence_text="Architected 20k TPS gateway"
    )
    test_db.add(child_q)
    test_db.commit()

    answer = InterviewAnswer(
        id=uuid4(),
        session_id=session.id,
        question_id=parent_q.id,
        candidate_answer="We utilized asynchronous event-driven pipelines with Redis buffer tiers and idempotent workers.",
        status="EVALUATED",
        overall_score=92.5
    )
    test_db.add(answer)
    test_db.commit()

    # 6. Populate cache
    import time
    from unittest.mock import MagicMock
    mock_cached_data = MagicMock()
    mock_cached_data.created_at = time.time()
    resume_retrieval_cache.set(resume.id, mock_cached_data)
    assert resume_retrieval_cache.get(resume.id) is not None

    # Verify rows exist before deletion
    assert test_db.query(Resume).count() == 1
    assert test_db.query(ResumeSkill).count() == 1
    assert test_db.query(Relationship).count() == 1
    assert test_db.query(ResumeChunk).count() == 1
    assert test_db.query(ResumeClaim).count() == 1
    assert test_db.query(RetrievalTrace).count() == 1
    assert test_db.query(InterviewSession).count() == 1
    assert test_db.query(InterviewQuestion).count() == 2
    assert test_db.query(InterviewAnswer).count() == 1

    saved_resume_id = resume.id
    saved_session_id = session.id

    # 7. Execute DELETE
    response = client.delete(f"/api/v1/resumes/{saved_resume_id}", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert "alice_lead_architect.pdf" in data["message"]

    # 8. Assert all child and parent records are removed from the database
    assert test_db.query(Resume).filter(Resume.id == saved_resume_id).first() is None
    assert test_db.query(ResumeSkill).filter(ResumeSkill.resume_id == saved_resume_id).count() == 0
    assert test_db.query(Relationship).filter(Relationship.resume_id == saved_resume_id).count() == 0
    assert test_db.query(ResumeChunk).filter(ResumeChunk.resume_id == saved_resume_id).count() == 0
    assert test_db.query(ResumeClaim).filter(ResumeClaim.resume_id == saved_resume_id).count() == 0
    assert test_db.query(RetrievalTrace).filter(RetrievalTrace.resume_id == saved_resume_id).count() == 0
    assert test_db.query(InterviewSession).filter(InterviewSession.resume_id == saved_resume_id).count() == 0
    assert test_db.query(InterviewQuestion).filter(InterviewQuestion.resume_id == saved_resume_id).count() == 0
    assert test_db.query(InterviewAnswer).filter(InterviewAnswer.session_id == saved_session_id).count() == 0
    assert test_db.query(InterviewAnswer).count() == 0

    # 9. Assert in-memory cache was invalidated
    assert resume_retrieval_cache.get(saved_resume_id) is None


def test_user_cannot_delete_other_users_resume(client: TestClient, test_db: Session):
    """Verifies that User B receives a 403 Forbidden when trying to delete User A's resume."""
    user_a = create_user(test_db, "usera@example.com", full_name="User A")
    user_b = create_user(test_db, "userb@example.com", full_name="User B")

    resume_a = Resume(
        id=uuid4(),
        user_id=user_a.id,
        filename="user_a_resume.pdf",
        raw_text="User A confidential resume text"
    )
    test_db.add(resume_a)
    test_db.commit()

    headers_b = auth_headers(user_b)
    resp = client.delete(f"/api/v1/resumes/{resume_a.id}", headers=headers_b)

    assert resp.status_code == 403
    assert "Forbidden" in resp.json()["detail"]

    # Ensure resume still exists in database
    assert test_db.query(Resume).filter(Resume.id == resume_a.id).first() is not None


def test_unauthenticated_cannot_delete_owned_resume(client: TestClient, test_db: Session):
    """Verifies that an unauthenticated caller receives 401 Unauthorized when trying to delete an owned resume."""
    user = create_user(test_db, "owner2@example.com", full_name="Owner 2")

    resume = Resume(
        id=uuid4(),
        user_id=user.id,
        filename="owned_resume.pdf",
        raw_text="Owned resume text"
    )
    test_db.add(resume)
    test_db.commit()

    resp = client.delete(f"/api/v1/resumes/{resume.id}")
    assert resp.status_code == 401

    # Ensure resume still exists
    assert test_db.query(Resume).filter(Resume.id == resume.id).first() is not None


def test_delete_nonexistent_resume_returns_404(client: TestClient, test_db: Session):
    """Verifies that attempting to delete a non-existent resume returns 404 Not Found."""
    user = create_user(test_db, "user3@example.com")
    headers = auth_headers(user)

    fake_id = uuid4()
    resp = client.delete(f"/api/v1/resumes/{fake_id}", headers=headers)
    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"].lower()


def test_legacy_unowned_resume_deletion(client: TestClient, test_db: Session):
    """
    Verifies that legacy unowned resumes (user_id=None):
    - Return 403 when an authenticated user attempts deletion
    - Can be deleted by anonymous clients for backward compatibility
    """
    unowned_resume = Resume(
        id=uuid4(),
        user_id=None,
        filename="legacy_sample.pdf",
        raw_text="Legacy test resume data"
    )
    test_db.add(unowned_resume)
    test_db.commit()

    user = create_user(test_db, "auth_user@example.com")
    headers = auth_headers(user)

    # 1. Authenticated user gets 403 Forbidden
    auth_resp = client.delete(f"/api/v1/resumes/{unowned_resume.id}", headers=headers)
    assert auth_resp.status_code == 403

    # 2. Anonymous client succeeds in deleting legacy unowned resume
    anon_resp = client.delete(f"/api/v1/resumes/{unowned_resume.id}")
    assert anon_resp.status_code == 200
    assert test_db.query(Resume).filter(Resume.id == unowned_resume.id).first() is None
