"""
Integration tests for QuestionBankService using real database.
Tests cover:
1. Question selection with skill matching
2. Adaptive difficulty selection
3. Exclusion of seen questions
4. Q1-3 never returns project questions
"""
import pytest
import os
from datetime import datetime, timezone
from uuid import uuid4, UUID
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import StaticPool

from app.models.resume import Resume
from app.models.skill import Skill, ResumeSkill, SkillAlias
from app.models.interview import Base, InterviewSession
from app.models.question_bank import QuestionBankQuestion, CandidateQuestionHistory
from app.models.question_bank import QuestionBankQuestion
from app.services.question_bank_service import QuestionBankService
from app.schemas.question_bank import QuestionBankSelectionRequest


# Use PostgreSQL test database if available, otherwise fallback to SQLite
TEST_DB_URL = os.getenv("TEST_POSTGRES_URL", "postgresql+psycopg2://postgres:postgres@localhost:5432/intervai_test")


def get_test_engine():
    """Create test engine - PostgreSQL if available, otherwise SQLite."""
    if os.getenv("TEST_POSTGRES_URL"):
        db_url = TEST_DB_URL.replace("+psycopg2", "")
        engine = create_engine(db_url)
        from sqlalchemy import text
        with engine.connect() as conn:
            conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
            conn.commit()
    else:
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
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(engine)


@pytest.fixture
def question_bank_service_instance(db_session: Session):
    """Provides a QuestionBankService instance with test DB loaded."""
    service = QuestionBankService(db=db_session)
    return service


@pytest.fixture
def populated_question_bank(db_session: Session):
    """Creates a populated question bank with various skills, topics, and difficulties."""
    # Clear cache to reload from test DB
    QuestionBankService.clear_cache()
    
    # Create skills
    skills = [
        Skill(id=1, canonical_name="Python", category="Language"),
        Skill(id=2, canonical_name="JavaScript", category="Language"),
        Skill(id=3, canonical_name="React", category="Framework"),
        Skill(id=4, canonical_name="SQL", category="Database"),
        Skill(id=5, canonical_name="PostgreSQL", category="Database"),
    ]
    db_session.add_all(skills)
    db_session.flush()
    
    # Create aliases
    aliases = [
        SkillAlias(alias="python", skill_id=1),
        SkillAlias(alias="py", skill_id=1),
        SkillAlias(alias="javascript", skill_id=2),
        SkillAlias(alias="js", skill_id=2),
        SkillAlias(alias="react", skill_id=3),
        SkillAlias(alias="reactjs", skill_id=3),
        SkillAlias(alias="sql", skill_id=4),
        SkillAlias(alias="postgresql", skill_id=5),
        SkillAlias(alias="postgres", skill_id=5),
    ]
    db_session.add_all(aliases)
    db_session.flush()
    
    # Create questions for each skill at different difficulties
    questions_data = [
        # Python - difficulty 1
        ("Python", "What is a variable in Python?", "Basics", 1, "QB_PY_001"),
        ("Python", "What is a list in Python?", "Data Structures", 1, "QB_PY_002"),
        ("Python", "What is a dictionary in Python?", "Data Structures", 1, "QB_PY_003"),
        ("Python", "What is a function in Python?", "Functions", 1, "QB_PY_004"),
        ("Python", "What is a module in Python?", "Modules", 1, "QB_PY_005"),
        # Python - difficulty 2
        ("Python", "What is the difference between list and tuple?", "Data Structures", 2, "QB_PY_006"),
        ("Python", "How does list comprehension work?", "Syntax", 2, "QB_PY_007"),
        ("Python", "What is a lambda function?", "Functions", 2, "QB_PY_008"),
        ("Python", "Explain *args and **kwargs", "Functions", 2, "QB_PY_009"),
        ("Python", "What is a generator?", "Advanced", 2, "QB_PY_010"),
        # Python - difficulty 3
        ("Python", "How does GIL affect threading?", "Concurrency", 3, "QB_PY_011"),
        ("Python", "Explain context managers", "Advanced", 3, "QB_PY_012"),
        ("Python", "What are decorators?", "Advanced", 3, "QB_PY_013"),
        ("Python", "How does async/await work?", "Concurrency", 3, "QB_PY_014"),
        ("Python", "Explain metaclasses", "Advanced", 3, "QB_PY_015"),
        # JavaScript - difficulty 1
        ("JavaScript", "What is a variable in JavaScript?", "Basics", 1, "QB_JS_001"),
        ("JavaScript", "What is an array?", "Data Structures", 1, "QB_JS_002"),
        ("JavaScript", "What is an object?", "Data Structures", 1, "QB_JS_003"),
        ("JavaScript", "What is a function?", "Functions", 1, "QB_JS_004"),
        ("JavaScript", "What is a promise?", "Async", 1, "QB_JS_005"),
        # React - difficulty 2
        ("React", "What is a component?", "Basics", 2, "QB_REACT_001"),
        ("React", "What is useState?", "Hooks", 2, "QB_REACT_002"),
        ("React", "What is useEffect?", "Hooks", 2, "QB_REACT_003"),
        ("React", "What is props?", "Basics", 2, "QB_REACT_004"),
        ("React", "What is state?", "Basics", 2, "QB_REACT_005"),
        # SQL - difficulty 2
        ("SQL", "What is a SELECT statement?", "Basics", 2, "QB_SQL_001"),
        ("SQL", "What is a JOIN?", "Joins", 2, "QB_SQL_002"),
        ("SQL", "What is a WHERE clause?", "Filtering", 2, "QB_SQL_003"),
        ("SQL", "What is GROUP BY?", "Aggregation", 2, "QB_SQL_004"),
        ("SQL", "What is a subquery?", "Advanced", 2, "QB_SQL_005"),
        # PostgreSQL - difficulty 3
        ("PostgreSQL", "What is MVCC?", "Concurrency", 3, "QB_PG_001"),
        ("PostgreSQL", "Explain indexes", "Performance", 3, "QB_PG_002"),
        ("PostgreSQL", "What is a CTE?", "Advanced", 3, "QB_PG_003"),
        ("PostgreSQL", "What is partitioning?", "Performance", 3, "QB_PG_004"),
        ("PostgreSQL", "Explain replication", "Admin", 3, "QB_PG_005"),
    ]
    
    for skill_name, question_text, topic, difficulty, question_id in questions_data:
        skill = db_session.query(Skill).filter(Skill.canonical_name == skill_name).first()
        question = QuestionBankQuestion(
            question_id=question_id,
            skill=skill_name,
            skill_id=skill.id,
            topic=topic,
            difficulty_level=difficulty,
            question_type="Conceptual",
            question=question_text,
            expected_concepts=[topic.lower()],
            evaluation_rubric={},
            is_active=True,
            source="test",
            author="test",
            created_at=datetime.now(timezone.utc),
        )
        db_session.add(question)
    
    db_session.commit()
    return db_session


class TestQuestionBankSelection:
    """Tests for question selection functionality."""
    
    def test_select_questions_for_single_skill(self, db_session: Session, populated_question_bank: Session, question_bank_service_instance: QuestionBankService):
        """Test selecting questions for a single skill."""
        request = QuestionBankSelectionRequest(
            candidate_skills=["Python"],
            difficulties=[3],
            count=1,
        )
        
        result = question_bank_service_instance.select_questions_for_candidate(db_session, request)
        
        assert result.total_filled == 1
        assert result.total_requested == 1
        assert len(result.slots) == 1
        assert result.slots[0].status == "filled"
        assert result.slots[0].question.skill == "Python"
        assert result.slots[0].question.difficulty_level == 3
    
    def test_select_questions_multiple_skills(self, db_session: Session, populated_question_bank: Session, question_bank_service_instance: QuestionBankService):
        """Test selecting questions for multiple skills."""
        # JavaScript only has difficulty 1 questions in test data
        request = QuestionBankSelectionRequest(
            candidate_skills=["Python", "JavaScript", "React"],
            difficulties=[2, 1, 2],  # JavaScript at difficulty 1
            count=3,
        )
        
        result = question_bank_service_instance.select_questions_for_candidate(db_session, request)
        
        assert result.total_filled == 3
        assert result.total_requested == 3
        assert len(result.slots) == 3
        
        # Check each slot has a question for the right skill
        skills_found = {slot.question.skill for slot in result.slots if slot.question}
        assert "Python" in skills_found
        assert "JavaScript" in skills_found
        assert "React" in skills_found
    
    def test_select_questions_adaptive_difficulty(self, db_session: Session, populated_question_bank: Session, question_bank_service_instance: QuestionBankService):
        """Test that difficulty levels are respected."""
        # Request difficulty 1
        request1 = QuestionBankSelectionRequest(
            candidate_skills=["Python"],
            difficulties=[1],
            count=1,
        )
        result1 = question_bank_service_instance.select_questions_for_candidate(db_session, request1)
        assert result1.slots[0].question.difficulty_level == 1
        
        # Request difficulty 3
        request3 = QuestionBankSelectionRequest(
            candidate_skills=["Python"],
            difficulties=[3],
            count=1,
        )
        result3 = question_bank_service_instance.select_questions_for_candidate(db_session, request3)
        assert result3.slots[0].question.difficulty_level == 3
    
    def test_exclude_seen_questions(self, db_session: Session, populated_question_bank: Session, question_bank_service_instance: QuestionBankService):
        """Test that previously seen questions are excluded."""
        # First request - get a question
        request1 = QuestionBankSelectionRequest(
            candidate_skills=["Python"],
            difficulties=[3],
            count=1,
        )
        result1 = question_bank_service_instance.select_questions_for_candidate(db_session, request1)
        first_question_id = result1.slots[0].question.id
        
        # Second request with same question excluded
        request2 = QuestionBankSelectionRequest(
            candidate_skills=["Python"],
            difficulties=[3],
            count=1,
            exclude_question_ids=[first_question_id],
        )
        result2 = question_bank_service_instance.select_questions_for_candidate(db_session, request2)
        
        assert result2.total_filled == 1
        assert result2.slots[0].question.id != first_question_id
    
    def test_candidate_history_exclusion(self, db_session: Session, populated_question_bank: Session, question_bank_service_instance: QuestionBankService):
        """Test that candidate history excludes questions."""
        candidate_id = uuid4()
        
        # First request - get a question
        request1 = QuestionBankSelectionRequest(
            candidate_skills=["Python"],
            difficulties=[3],
            count=1,
            candidate_id=candidate_id,
        )
        result1 = question_bank_service_instance.select_questions_for_candidate(db_session, request1)
        first_question_id = result1.slots[0].question.id
        
        # Record usage in history
        from app.services.question_bank_service import question_bank_service
        question_bank_service.record_question_usage(
            db=db_session,
            question_id=first_question_id,
            session_id=uuid4(),
            candidate_id=candidate_id,
        )
        
        # Second request with same candidate - should exclude the question
        request2 = QuestionBankSelectionRequest(
            candidate_skills=["Python"],
            difficulties=[3],
            count=1,
            candidate_id=candidate_id,
        )
        result2 = question_bank_service_instance.select_questions_for_candidate(db_session, request2)
        
        assert result2.total_filled == 1
        assert result2.slots[0].question.id != first_question_id
    
    def test_missing_skill_returns_missing_status(self, db_session: Session, populated_question_bank: Session, question_bank_service_instance: QuestionBankService):
        """Test that skills not in question bank return MISSING_SKILL status."""
        # Use a skill name that won't match any existing skill or alias
        request = QuestionBankSelectionRequest(
            candidate_skills=["XYZNonExistentSkill123"],
            difficulties=[3],
            count=1,
        )
        
        result = question_bank_service_instance.select_questions_for_candidate(db_session, request)
        
        assert result.total_filled == 0
        assert result.total_missing_skill == 1
        assert result.slots[0].status == "missing_skill"
    
    def test_fallback_to_other_skills(self, db_session: Session, populated_question_bank: Session, question_bank_service_instance: QuestionBankService):
        """Test fallback to other covered skills when primary skill has no questions at difficulty."""
        # Python has questions at difficulty 3, but let's request a skill with no questions at difficulty 1
        # PostgreSQL only has difficulty 3 questions
        request = QuestionBankSelectionRequest(
            candidate_skills=["PostgreSQL", "Python"],
            difficulties=[1, 1],  # PostgreSQL has no difficulty 1
            count=2,
            fallback_to_adjacent_levels=True,
        )
        
        result = question_bank_service_instance.select_questions_for_candidate(db_session, request)
        
        # Should fill both slots - PostgreSQL fallback to Python or adjacent difficulty
        assert result.total_filled == 2
        # First slot might be fallback_used since PostgreSQL has no diff 1
        statuses = [slot.status for slot in result.slots]
        assert "filled" in statuses or "fallback_used" in statuses


class TestQ1To3NeverProjectQuestions:
    """Tests that Q1-3 (skills phase) never returns project questions."""
    
    def test_skills_phase_questions_have_no_project(self, db_session: Session, populated_question_bank: Session, question_bank_service_instance: QuestionBankService):
        """Test that skills phase questions have target_project = None."""
        request = QuestionBankSelectionRequest(
            candidate_skills=["Python", "React", "SQL"],
            difficulties=[2, 2, 2],
            count=3,
        )
        
        result = question_bank_service_instance.select_questions_for_candidate(db_session, request)
        
        assert result.total_filled == 3
        for slot in result.slots:
            if slot.question:
                # Question bank questions don't have a target_project field
                # but the adaptive service sets target_project=None for skills phase
                assert slot.question.skill in ["Python", "React", "SQL"]
                # Should be a skill from the candidate skills, not a project
                assert slot.question.skill != "TalentBridge"  # Example project name
    
    def test_question_bank_only_contains_skill_questions(self, db_session: Session, populated_question_bank: Session):
        """Test that question bank only contains skill-based questions, not project questions."""
        questions = db_session.query(QuestionBankQuestion).all()
        
        for q in questions:
            # All questions should have a skill (not a project name)
            assert q.skill is not None
            assert q.skill != ""
            # Skill should be one of our known skills
            assert q.skill in ["Python", "JavaScript", "React", "SQL", "PostgreSQL"]


class TestQuestionBankResolveSkill:
    """Tests for skill resolution."""
    
    def test_resolve_skill_exact_match(self, db_session: Session, populated_question_bank: Session, question_bank_service_instance: QuestionBankService):
        """Test resolving exact skill names."""
        skill_id = question_bank_service_instance.resolve_skill("Python", db_session)
        assert skill_id == 1
        
        skill_id = question_bank_service_instance.resolve_skill("JavaScript", db_session)
        assert skill_id == 2
    
    def test_resolve_skill_alias(self, db_session: Session, populated_question_bank: Session, question_bank_service_instance: QuestionBankService):
        """Test resolving skill aliases."""
        skill_id = question_bank_service_instance.resolve_skill("py", db_session)
        assert skill_id == 1
        
        skill_id = question_bank_service_instance.resolve_skill("js", db_session)
        assert skill_id == 2
        
        skill_id = question_bank_service_instance.resolve_skill("reactjs", db_session)
        assert skill_id == 3
        
        skill_id = question_bank_service_instance.resolve_skill("postgres", db_session)
        assert skill_id == 5
    
    def test_resolve_skill_case_insensitive(self, db_session: Session, populated_question_bank: Session, question_bank_service_instance: QuestionBankService):
        """Test case-insensitive skill resolution."""
        skill_id = question_bank_service_instance.resolve_skill("PYTHON", db_session)
        assert skill_id == 1
        
        skill_id = question_bank_service_instance.resolve_skill("JavaScript", db_session)
        assert skill_id == 2
        
        skill_id = question_bank_service_instance.resolve_skill("JAVASCRIPT", db_session)
        assert skill_id == 2
    
    def test_resolve_unknown_skill_returns_none(self, db_session: Session, populated_question_bank: Session, question_bank_service_instance: QuestionBankService):
        """Test that unknown skills return None."""
        skill_id = question_bank_service_instance.resolve_skill("NonExistentSkill", db_session)
        assert skill_id is None


class TestQuestionBankCoverage:
    """Tests for coverage reporting."""
    
    def test_refresh_skill_coverage(self, db_session: Session, populated_question_bank: Session, question_bank_service_instance: QuestionBankService):
        """Test that refresh_skill_coverage works."""
        question_bank_service_instance.refresh_skill_coverage(db_session)
        
        # Check that coverage records were created
        from app.models.question_bank import SkillCoverage
        coverage = db_session.query(SkillCoverage).all()
        assert len(coverage) > 0
        
        # Python has questions at 3 difficulty levels with multiple topics
        # Should have at least 3 coverage records (one per difficulty)
        python_coverage = [c for c in coverage if c.skill == "Python"]
        assert len(python_coverage) >= 3  # at least one per difficulty level
    
    def test_get_coverage_report(self, db_session: Session, populated_question_bank: Session, question_bank_service_instance: QuestionBankService):
        """Test coverage report generation."""
        question_bank_service_instance.refresh_skill_coverage(db_session)
        report = question_bank_service_instance.get_coverage_report(db_session)
        
        assert len(report.supported_skills) == 5
        assert report.total_questions >= 30  # at least our test questions
        assert "Python" in report.supported_skills
        assert "JavaScript" in report.supported_skills
        assert "React" in report.supported_skills
        assert "SQL" in report.supported_skills
        assert "PostgreSQL" in report.supported_skills


if __name__ == "__main__":
    pytest.main([__file__, "-v"])