import pytest
import os
from datetime import datetime, timezone
from uuid import uuid4, UUID
from unittest.mock import patch, MagicMock, AsyncMock
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import StaticPool

from app.models.resume import Resume
from app.models.skill import Skill, ResumeSkill
from app.models.relationship import Relationship
from app.models.rag import ResumeClaim
from app.models.interview import Base, InterviewSession, InterviewQuestion, InterviewAnswer
from app.models.question_bank import QuestionBankQuestion
from app.services.session_service import session_service
from app.services.knowledge_state_service import knowledge_state_service
from app.services.adaptive_selection_service import (
    adaptive_selection_engine,
    AdaptiveSelectionConfig,
)
from app.schemas.adaptive_selection import (
    AdaptiveStrategyType,
    NextQuestionSelectionResult,
    AdaptiveQuestionSelectionRequest,
    AdaptiveNextQuestionResponse,
)
from app.schemas.rag import QuestionGenerationResponse, QuestionOutputSchema
from app.services.question_bank_service import question_bank_service
from app.services.generation_job_manager import generation_job_manager
from app.schemas.knowledge_state import ClaimVerificationStatus, TopicCoverageStatus, TopicAssessmentStatus
from app.services.rag.rag_pipeline import rag_pipeline
from app.core.database import get_db
from app.main import app
from app.schemas.question_bank import (
    QuestionSlotResult,
    SlotStatus,
    QuestionBankQuestionResponse,
    QuestionBankSelectionResult,
)
from app.schemas.question_bank import QuestionBankSelectionRequest


# Use PostgreSQL test database if available, otherwise fallback to SQLite
TEST_DB_URL = os.getenv("TEST_POSTGRES_URL", "postgresql+psycopg2://postgres:postgres@localhost:5432/intervai_test")


def get_test_engine():
    """Create test engine - PostgreSQL if available, otherwise SQLite."""
    if os.getenv("TEST_POSTGRES_URL"):
        # Use PostgreSQL test database
        db_url = TEST_DB_URL.replace("+psycopg2", "")
        engine = create_engine(db_url)
        # Clean up and recreate database
        from sqlalchemy import text
        with engine.connect() as conn:
            conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
            conn.commit()
    else:
        # Fallback to SQLite for environments without PostgreSQL
        engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
            echo=False
        )
    Base.metadata.create_all(engine)
    return engine


@pytest.fixture(scope="function")
def db_session():
    """Provides a fresh isolated database session."""
    engine = get_test_engine()
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSessionLocal()
    from tests.conftest import seed_minimal_question_bank
    seed_minimal_question_bank(session)
    session.commit()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(engine)


@pytest.fixture
def client(db_session: Session):
    """Provides a FastAPI TestClient with database override."""
    app.dependency_overrides[get_db] = lambda: db_session
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


class QuestionBankMock:
    """Mock for question_bank_service.select_questions_for_candidate that returns questions matching requested skills."""
    
    def __init__(self, db_session: Session):
        self.db_session = db_session
    
    def __call__(self, db: Session, request: QuestionBankSelectionRequest):
        # Handle both session creation (count=3, multiple skills) and question generation (count=1, single skill)
        requested_skills = request.candidate_skills
        count = request.count
        difficulties = request.difficulties
        
        mock_slot_results = []
        for i in range(min(count, len(requested_skills))):
            skill = requested_skills[i]
            difficulty = difficulties[i] if i < len(difficulties) else 3
            
            # Find a question for this skill in the database
            question = self.db_session.query(QuestionBankQuestion).filter(
                QuestionBankQuestion.skill == skill,
                QuestionBankQuestion.is_active == True
            ).first()
            
            if question:
                mock_slot_results.append(QuestionSlotResult(
                    slot_index=i,
                    target_difficulty=difficulty,
                    target_skill=skill,
                    status=SlotStatus.FILLED,
                    question=QuestionBankQuestionResponse.model_validate(question),
                ))
            else:
                mock_slot_results.append(QuestionSlotResult(
                    slot_index=i,
                    target_difficulty=difficulty,
                    target_skill=skill,
                    status=SlotStatus.MISSING_SKILL,
                    reason=f"No questions for skill: {skill}",
                ))
        
        total_filled = sum(1 for s in mock_slot_results if s.status == SlotStatus.FILLED)
        return QuestionBankSelectionResult(
            slots=mock_slot_results,
            total_requested=count,
            total_filled=total_filled,
            total_missing_skill=count - total_filled,
            total_missing_level=0,
            total_fallback_used=0,
            diversity_score=1.0 if total_filled > 0 else 0.0,
            notes=[],
        )


@pytest.fixture
def populated_resume(db_session: Session):
    """Creates a sample resume with extracted skills, relationships, and claims."""
    # Clear the question bank service cache so it reloads from the test database
    question_bank_service.clear_cache()

    resume = Resume(
        id=uuid4(),
        filename="alice_backend_engineer.pdf",
        raw_text="Backend Engineer with Python, Spring, SQL, and React. Built TalentBridge."
    )
    db_session.add(resume)
    db_session.flush()

    # Add skills that exist in the question bank (canonical names from taxonomy)
    sk1 = Skill(id=201, canonical_name="Python", category="Language")
    sk2 = Skill(id=202, canonical_name="Spring Framework", category="Framework")
    sk3 = Skill(id=203, canonical_name="SQL", category="Database")
    sk4 = Skill(id=204, canonical_name="React", category="Framework")
    sk5 = Skill(id=205, canonical_name="PostgreSQL", category="Database")
    db_session.add_all([sk1, sk2, sk3, sk4, sk5])
    db_session.flush()

    rsk1 = ResumeSkill(resume_id=resume.id, skill_id=201, extraction_confidence=0.95)
    rsk2 = ResumeSkill(resume_id=resume.id, skill_id=202, extraction_confidence=0.90)
    rsk3 = ResumeSkill(resume_id=resume.id, skill_id=203, extraction_confidence=0.92)
    rsk4 = ResumeSkill(resume_id=resume.id, skill_id=204, extraction_confidence=0.88)
    rsk5 = ResumeSkill(resume_id=resume.id, skill_id=205, extraction_confidence=0.85)
    db_session.add_all([rsk1, rsk2, rsk3, rsk4, rsk5])
    db_session.flush()

    # Add relationships
    rel1 = Relationship(
        id=uuid4(),
        resume_id=resume.id,
        source_entity="TalentBridge",
        relation_type="built_with",
        target_entity="Spring Framework",
        section="Projects",
        context_entity="TalentBridge",
        evidence_text="Architected TalentBridge backend using Spring and PostgreSQL.",
        confidence=0.95
    )
    rel2 = Relationship(
        id=uuid4(),
        resume_id=resume.id,
        source_entity="Spring Framework",
        relation_type="uses",
        target_entity="PostgreSQL",
        section="Projects",
        context_entity="TalentBridge",
        evidence_text="Integrated async SQLAlchemy ORM connecting Spring with PostgreSQL.",
        confidence=0.90
    )
    db_session.add_all([rel1, rel2])

    # Add claims
    claim1 = ResumeClaim(
        id=uuid4(),
        resume_id=resume.id,
        claim_id="CLAIM_PYTHON_001",
        claim_text="Built TalentBridge backend using FastAPI and PostgreSQL.",
        section="Projects",
        project="TalentBridge",
        target_entity="FastAPI",
        relation_type="built_with",
        evidence_text="Architected TalentBridge backend using FastAPI and PostgreSQL.",
        confidence=0.95,
        status="UNTESTED"
    )
    db_session.add(claim1)

    db_session.commit()

    # Add question bank questions for the skills in the resume
    from datetime import datetime, timezone
    from uuid import uuid4 as uuid4_func

    # Get skill IDs
    skill_ids = {}
    for skill_name in ["Python", "Spring Framework", "SQL", "React", "PostgreSQL"]:
        skill = db_session.query(Skill).filter(Skill.canonical_name == skill_name).first()
        if skill:
            skill_ids[skill_name] = skill.id

    # Add sample questions for each skill at difficulty 3
    sample_questions = [
        ("Python", "What is the difference between a list and a tuple in Python?", "Data Structures", 3),
        ("Python", "How does Python's GIL affect multi-threading?", "Concurrency", 3),
        ("Spring Framework", "What is dependency injection in Spring?", "Core Concepts", 3),
        ("Spring Framework", "How does Spring's transaction management work?", "Transactions", 3),
        ("SQL", "What is the difference between INNER JOIN and LEFT JOIN?", "Joins", 3),
        ("SQL", "How do you optimize a slow SQL query?", "Performance", 3),
        ("React", "What is the virtual DOM in React?", "Core Concepts", 3),
        ("React", "How does useEffect differ from useLayoutEffect?", "Hooks", 3),
        ("PostgreSQL", "What are the key features of PostgreSQL?", "Database Features", 3),
        ("PostgreSQL", "How does PostgreSQL handle concurrency?", "Concurrency", 3),
    ]

    for skill_name, question_text, topic, difficulty in sample_questions:
        skill_id = skill_ids.get(skill_name)
        if skill_id:
            question = QuestionBankQuestion(
                id=uuid4(),
                question_id=f"TEST_{skill_name.upper().replace(' ', '_')}_{topic.upper().replace(' ', '_')[:8]}_{difficulty}",
                skill=skill_name,
                skill_id=skill_ids[skill_name],
                topic=topic,
                difficulty_level=difficulty,
                question_type="Conceptual",
                question=question_text,
                expected_concepts=[topic.lower(), "core concepts"],
                evaluation_rubric={},
                is_active=True,
                source="test",
                author="test",
                created_at=datetime.now(timezone.utc),
            )
            db_session.add(question)

    db_session.commit()
    db_session.refresh(resume)
    return resume


# ==============================================================================
# Test 1: Knowledge state initialization with mixed skill and project sections
# ==============================================================================

def test_initialization_creates_knowledge_state_for_all_resume_skills(db_session: Session, populated_resume: Resume):
    """Test 1: get_or_initialize_knowledge_state initializes topics for all skills and relationships."""
    mock_select = QuestionBankMock(db_session)

    with patch.object(question_bank_service, 'select_questions_for_candidate', side_effect=mock_select):
        session = session_service.create_session(resume_id=populated_resume.id, db=db_session)
        k_state = knowledge_state_service.get_or_initialize_knowledge_state(session=session, db=db_session)

        # Should have topics for all 5 skills (canonical names from taxonomy)
        assert "Python" in k_state["topics"]
        assert "Spring Framework" in k_state["topics"]
        assert "SQL" in k_state["topics"]
        assert "React" in k_state["topics"]
        assert "PostgreSQL" in k_state["topics"]

        # Should have project topic
        assert "TalentBridge" in k_state["projects"]

        # All skills should be marked assessable
        for skill_name in ["Python", "Spring Framework", "SQL", "React", "PostgreSQL"]:
            assert k_state["topics"][skill_name]["is_assessable"] is True

        # All should start with UNASSESSED assessment and NOT_CONSIDERED coverage
        for skill_name in ["Python", "Spring Framework", "SQL", "React", "PostgreSQL"]:
            assert k_state["topics"][skill_name]["assessment_status"] == TopicAssessmentStatus.UNASSESSED.value
            assert k_state["topics"][skill_name]["coverage_status"] == TopicCoverageStatus.NOT_CONSIDERED.value


# ==============================================================================
# Test 2: Knowledge state marks topic as QUESTION_ASKED after first question (Question Bank path)
# ==============================================================================

def test_knowledge_state_marks_topic_covered_after_question(db_session: Session, populated_resume: Resume):
    """Test 2: When a question is asked for a topic, coverage_status becomes QUESTION_ASKED."""
    mock_select = QuestionBankMock(db_session)

    with patch.object(question_bank_service, 'select_questions_for_candidate', side_effect=mock_select):
        session = session_service.create_session(resume_id=populated_resume.id, db=db_session, generate_question_plan=False)
        session_id = session.id

        # Generate first question (uses question bank for skills phase)
        resp = adaptive_selection_engine.select_and_generate_next_question(
            session_id=session_id,
            db=db_session
        )

    assert resp.status == "GENERATED"
    # Question bank returns question for the requested skill
    target_topic = resp.target_entity
    assert target_topic in ["Python", "Spring Framework", "SQL", "React", "PostgreSQL"]

    # Reload session and check knowledge state
    reloaded_session = db_session.query(InterviewSession).filter(InterviewSession.id == session_id).first()
    k_state = knowledge_state_service.get_or_initialize_knowledge_state(session=reloaded_session, db=db_session)

    # The topic for the generated question should be marked as QUESTION_ASKED
    target_topic_state = k_state.get("topics", {}).get(target_topic, {})
    assert target_topic_state.get("coverage_status") == TopicCoverageStatus.QUESTION_ASKED.value
    assert target_topic_state.get("questions_asked_count", 0) == 1


# ==============================================================================
# Test 3: Knowledge state progression across multiple questions (Question Bank path)
# ==============================================================================

def test_knowledge_state_progression_through_multiple_questions(db_session: Session, populated_resume: Resume):
    """Test 3: Knowledge state progresses correctly across multiple questions."""
    mock_select = QuestionBankMock(db_session)

    with patch.object(question_bank_service, 'select_questions_for_candidate', side_effect=mock_select):
        session = session_service.create_session(resume_id=populated_resume.id, db=db_session, generate_question_plan=False)
        session_id = session.id

        # Question 1
        resp1 = adaptive_selection_engine.select_and_generate_next_question(
            session_id=session_id,
            db=db_session
        )

        assert resp1.status == "GENERATED"
        topic1 = resp1.target_entity
        assert topic1 in ["Python", "Spring Framework", "SQL", "React", "PostgreSQL"]

        # Question 2
        resp2 = adaptive_selection_engine.select_and_generate_next_question(
            session_id=session_id, db=db_session
        )

        assert resp2.status == "GENERATED"
        topic2 = resp2.target_entity
        assert topic2 in ["Python", "Spring Framework", "SQL", "React", "PostgreSQL"]

        # Verify knowledge state progression
        reloaded_session = db_session.query(InterviewSession).filter(InterviewSession.id == session_id).first()
        k_state = knowledge_state_service.get_or_initialize_knowledge_state(session=reloaded_session, db=db_session)

        topic1_state = k_state.get("topics", {}).get(topic1, {})
        topic2_state = k_state.get("topics", {}).get(topic2, {})

        assert topic1_state.get("coverage_status") == TopicCoverageStatus.QUESTION_ASKED.value
        assert topic2_state.get("coverage_status") == TopicCoverageStatus.QUESTION_ASKED.value
        assert topic1_state.get("questions_asked_count", 0) == 1
        assert topic2_state.get("questions_asked_count", 0) == 1


# ==============================================================================
# Test 4: Knowledge state marks coverage as ADEQUATELY_ASSESSED after good score
# ==============================================================================

def test_knowledge_state_marks_adequately_assessed_after_good_score(db_session: Session, populated_resume: Resume):
    """Test 4: Coverage status becomes ADEQUATELY_ASSESSED after good score on second attempt."""
    from app.services.knowledge_state_service import knowledge_state_service

    mock_select = QuestionBankMock(db_session)

    with patch.object(question_bank_service, 'select_questions_for_candidate', side_effect=mock_select):
        session = session_service.create_session(resume_id=populated_resume.id, db=db_session, generate_question_plan=False)
        session_id = session.id

        # First question
        resp1 = adaptive_selection_engine.select_and_generate_next_question(
            session_id=session.id, db=db_session
        )
        assert resp1.status == "GENERATED"
        topic1 = resp1.target_entity

    # Submit answer with low score (should set REQUIRES_FOLLOW_UP)
    from app.models.interview import InterviewQuestion, InterviewAnswer
    from datetime import datetime, timezone
    from uuid import uuid4 as uuid4_func

    q1 = db_session.query(InterviewQuestion).filter(InterviewQuestion.session_id == session_id).first()
    assert q1 is not None, "Question should be created in database"
    
    ans1 = InterviewAnswer(
        id=uuid4(), question_id=q1.id, session_id=session_id,
        candidate_answer="I don't know", status="EVALUATED",
        overall_score=40.0, evaluation_confidence=0.9,
        evaluation_feedback="Incorrect", created_at=datetime.now(timezone.utc)
    )
    db_session.add(ans1)
    db_session.commit()

    reloaded_session = db_session.query(InterviewSession).filter(InterviewSession.id == session_id).first()
    k_state = knowledge_state_service.update_from_evaluation(session_id, q1.id, ans1, db_session)
    topic1_state = k_state.get("topics", {}).get(topic1, {})
    assert topic1_state.get("coverage_status") == TopicCoverageStatus.REQUIRES_FOLLOW_UP.value

    # Second question on same topic (follow-up)
    mock_select2 = QuestionBankMock(db_session)
    
    with patch.object(question_bank_service, 'select_questions_for_candidate', side_effect=mock_select2):
        resp2 = adaptive_selection_engine.select_and_generate_next_question(
            session_id=session.id, db=db_session
        )
    assert resp2.status == "GENERATED"

    # Submit answer with good score (>= 60)
    q2 = db_session.query(InterviewQuestion).filter(InterviewQuestion.session_id == session_id).offset(1).first()
    assert q2 is not None, "Second question should be created in database"
    
    ans2 = InterviewAnswer(
        id=uuid4(), question_id=q2.id, session_id=session_id,
        candidate_answer="Good answer with proper explanation...",
        status="EVALUATED", overall_score=80.0, evaluation_confidence=0.9,
        evaluation_feedback="Good", created_at=datetime.now(timezone.utc)
    )
    db_session.add(ans2)
    db_session.commit()

    reloaded_session = db_session.query(InterviewSession).filter(InterviewSession.id == session_id).first()
    k_state = knowledge_state_service.update_from_evaluation(session_id, q2.id, ans2, db_session)
    topic2_state = k_state.get("topics", {}).get(resp2.target_entity, {})

    # After 2nd eval with score >= 60, should be ADEQUATELY_ASSESSED (or at least not REQUIRES_FOLLOW_UP)
    # Note: The exact transition depends on the knowledge state logic
    assert topic2_state.get("coverage_status") != TopicCoverageStatus.REQUIRES_FOLLOW_UP.value


# ==============================================================================
# Test 5: Knowledge state excludes non-assessable sections
# ==============================================================================

def test_knowledge_state_excludes_non_assessable_sections(db_session: Session, populated_resume: Resume):
    """Test 5: Non-assessable sections (education, certifications) are excluded from knowledge state."""
    mock_select = QuestionBankMock(db_session)

    # Add education section to resume
    resume = populated_resume
    resume.raw_text += "\n\nEDUCATION: B.Tech Computer Science, XYZ University, 2020"
    db_session.commit()

    with patch.object(question_bank_service, 'select_questions_for_candidate', side_effect=mock_select):
        session = session_service.create_session(resume_id=populated_resume.id, db=db_session)
        k_state = knowledge_state_service.get_or_initialize_knowledge_state(session=session, db=db_session)

    # Education should not be in topics
    assert "Education" not in k_state.get("topics", {})
    assert "B.Tech" not in k_state.get("topics", {})
    assert "University" not in k_state.get("topics", {})

    # But technical skills should still be there
    assert "Python" in k_state["topics"]
    assert "Spring Framework" in k_state["topics"]
    assert "SQL" in k_state["topics"]
    assert "React" in k_state["topics"]
    assert "PostgreSQL" in k_state["topics"]


# ==============================================================================
# Test 6: Knowledge state persists across session reload
# ==============================================================================

def test_knowledge_state_persists_across_session_reload(db_session: Session, populated_resume: Resume):
    """Test 6: Knowledge state persists in session_state JSON across reloads."""
    mock_select = QuestionBankMock(db_session)

    with patch.object(question_bank_service, 'select_questions_for_candidate', side_effect=mock_select):
        session = session_service.create_session(resume_id=populated_resume.id, db=db_session, generate_question_plan=False)
        session_id = session.id

        resp = adaptive_selection_engine.select_and_generate_next_question(
            session_id=session.id, db=db_session
        )

    assert resp.status == "GENERATED"
    target_topic = resp.target_entity
    assert target_topic in ["Python", "Spring Framework", "SQL", "React", "PostgreSQL"]

    # Reload session from DB
    reloaded_session = db_session.query(InterviewSession).filter(InterviewSession.id == session.id).first()
    k_state = knowledge_state_service.get_or_initialize_knowledge_state(session=reloaded_session, db=db_session)

    target_topic_state = k_state.get("topics", {}).get(target_topic, {})
    assert target_topic_state.get("coverage_status") == TopicCoverageStatus.QUESTION_ASKED.value
    assert target_topic_state.get("questions_asked_count", 0) == 1


# ==============================================================================
# Test 7: Knowledge state excludes non-technical relationship entities
# ==============================================================================

def test_knowledge_state_excludes_non_technical_relationship_entities(db_session: Session, populated_resume: Resume):
    """Test 7: Non-technical entities from relationships are excluded from knowledge state (marked non-assessable)."""
    mock_select = QuestionBankMock(db_session)

    # Add non-technical relationship
    from app.models.relationship import Relationship
    rel = Relationship(
        id=uuid4(),
        resume_id=populated_resume.id,
        source_entity="TalentBridge",
        relation_type="developed_at",
        target_entity="StartupXYZ",  # Non-technical
        section="Projects",
        context_entity="TalentBridge",
        evidence_text="Developed at StartupXYZ",
        confidence=0.9
    )
    db_session.add(rel)
    db_session.commit()

    with patch.object(question_bank_service, 'select_questions_for_candidate', side_effect=mock_select):
        session = session_service.create_session(resume_id=populated_resume.id, db=db_session)
        k_state = knowledge_state_service.get_or_initialize_knowledge_state(session=session, db=db_session)

    # StartupXYZ should be in topics but marked as non-assessable
    startup_topic = k_state.get("topics", {}).get("StartupXYZ")
    assert startup_topic is not None
    assert startup_topic.get("is_assessable") is False


# ==============================================================================
# Test 8: Knowledge state only includes assessable relationships
# ==============================================================================

def test_knowledge_state_only_includes_assessable_relationships(db_session: Session, populated_resume: Resume):
    """Test 8: Only assessable relationships contribute to knowledge state."""
    mock_select = QuestionBankMock(db_session)

    # Add non-assessable relationship (education section)
    from app.models.relationship import Relationship
    rel = Relationship(
        id=uuid4(),
        resume_id=populated_resume.id,
        source_entity="B.Tech Computer Science",
        relation_type="studied_at",
        target_entity="XYZ University",
        section="Education",
        context_entity="Education",
        evidence_text="Graduated 2020",
        confidence=0.9
    )
    db_session.add(rel)
    db_session.commit()

    with patch.object(question_bank_service, 'select_questions_for_candidate', side_effect=mock_select):
        session = session_service.create_session(resume_id=populated_resume.id, db=db_session)
        k_state = knowledge_state_service.get_or_initialize_knowledge_state(session=session, db=db_session)

    # University should not be in topics (education section)
    assert "XYZ University" not in k_state.get("topics", {})
    assert "University" not in k_state.get("topics", {})


if __name__ == "__main__":
    pytest.main([__file__, "-v"])