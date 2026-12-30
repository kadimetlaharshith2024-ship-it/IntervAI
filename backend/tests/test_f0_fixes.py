import json
import pytest
from uuid import uuid4
from typing import Dict, Any, Optional
from fastapi import HTTPException, BackgroundTasks
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.types import ARRAY
from sqlalchemy.pool import StaticPool
from pathlib import Path
import importlib

# Register SQLite ARRAY compatibility for in-memory testing
compiles(ARRAY, "sqlite")(lambda type_, compiler, **kw: "JSON")

from app.models.resume import Resume
from app.models.interview import Base, InterviewSession, InterviewQuestion, InterviewAnswer
from app.models.relationship import Relationship
from app.models.rag import ResumeClaim
from app.schemas.contradiction import (
    ContradictionStatus,
    ContradictionType,
    ContradictionSeverity,
)
from app.services.evaluation.contradiction_analyzer import (
    contradiction_analyzer,
    ContradictionScoringPolicy,
)
from app.services.llm.base import BaseLLMProvider, LLMGenerationResult
from app.services.evaluation.evaluator import AnswerEvaluatorService
from app.services.evaluation.rubric import RUBRIC_VERSION, DIMENSION_KEYS, CATEGORY_WEIGHTS


# --- Pytest Fixtures for In-Memory SQLite DB ---

from sqlalchemy.pool import StaticPool

@pytest.fixture(scope="function")
def db_session():
    """Provides a clean in-memory SQLite database session for each test function."""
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


# --- Mock Provider Classes for Specific Test Scenarios ---

class ConfigurableMockProvider(BaseLLMProvider):
    """Mock LLM provider returning predetermined or customizable structured responses."""
    def __init__(self, responses: Optional[list] = None, raise_exc: Optional[Exception] = None):
        self.responses = responses or []
        self.raise_exc = raise_exc
        self.call_count = 0

    def generate_structured(self, prompt: str, system_instruction: str, temperature: float = 0.2) -> LLMGenerationResult:
        self.call_count += 1
        if self.raise_exc:
            raise self.raise_exc

        if self.responses:
            idx = min(self.call_count - 1, len(self.responses) - 1)
            resp = self.responses[idx]
            if isinstance(resp, Exception):
                raise resp
            return LLMGenerationResult(
                raw_content=json.dumps(resp),
                parsed_json=resp,
                provider="mock-configurable",
                model="mock-v1",
                latency_ms=12.5,
                usage={"prompt_tokens": 100, "candidates_tokens": 50}
            )

        # Default standard response
        default_resp = {
            "scores": {
                "technical_accuracy": 90.0,
                "conceptual_understanding": 85.0,
                "completeness": 80.0,
                "depth_and_specificity": 85.0,
                "practical_reasoning": 90.0,
                "evidence_alignment": 80.0,
            },
            "feedback": {
                "summary": "Strong technical explanation with clear architectural rationale.",
                "strengths": ["Accurate explanation of caching layers", "Well-reasoned trade-offs"],
                "weaknesses": ["Could elaborate on cold-start latency"],
                "missing_concepts": [],
                "key_takeaways": "Discuss fallback mechanisms for cache stampedes."
            }
        }
        return LLMGenerationResult(
            raw_content=json.dumps(default_resp),
            parsed_json=default_resp,
            provider="mock-configurable",
            model="mock-v1",
            latency_ms=12.5,
            usage={"prompt_tokens": 100, "candidates_tokens": 50}
        )


# --- Sample Setup Fixture ---

@pytest.fixture
def sample_setup(db_session: Session):
    """Creates a sample resume, session, and questions for testing."""
    from app.models.resume import Resume
    from app.models.interview import InterviewSession, InterviewQuestion
    from app.models.skill import Skill, ResumeSkill
    from app.models.relationship import Relationship
    from app.models.rag import ResumeChunk
    import uuid
    
    resume = Resume(
        id=uuid.uuid4(),
        filename="test_resume.pdf",
        raw_text="SKILLS: Python, PostgreSQL\nPROJECTS:\nCampusBridge: High-throughput backend in Python and PostgreSQL."
    )
    db_session.add(resume)
    db_session.flush()

    # Skills
    sk_py = Skill(canonical_name="Python", category="Programming Language")
    sk_pg = Skill(canonical_name="PostgreSQL", category="Database")
    db_session.add_all([sk_py, sk_pg])
    db_session.flush()

    db_session.add_all([
        ResumeSkill(resume_id=resume.id, skill_id=sk_py.id, extraction_confidence=0.95),
        ResumeSkill(resume_id=resume.id, skill_id=sk_pg.id, extraction_confidence=0.95),
    ])

    # Project relationship
    r1 = Relationship(
        resume_id=resume.id,
        source_entity="CampusBridge",
        relation_type="BUILT_WITH",
        target_entity="Python",
        section="Projects",
        context_entity="CampusBridge",
        evidence_text="CampusBridge built with Python"
    )
    r2 = Relationship(
        resume_id=resume.id,
        source_entity="CampusBridge",
        relation_type="BUILT_WITH",
        target_entity="PostgreSQL",
        section="Projects",
        context_entity="CampusBridge",
        evidence_text="Containerized CampusBridge using PostgreSQL"
    )
    db_session.add_all([r1, r2])

    # Chunks
    c_proj = ResumeChunk(
        resume_id=resume.id,
        chunk_id="chk_proj_1",
        section="Projects",
        project="CampusBridge",
        chunk_text="CampusBridge: High-throughput backend built with Python and containerized with PostgreSQL.",
        embedding_model="text-embedding-3-small"
    )
    db_session.add(c_proj)
    db_session.commit()

    # Questions
    q_proj = InterviewQuestion(
        id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        resume_id=resume.id,
        question_text="How did you implement the database layer in CampusBridge?",
        category="Architecture",
        difficulty=3,
        target_entity="PostgreSQL",
        target_project="CampusBridge",
        evidence_ids=[],
        evidence_text="CampusBridge: High-throughput backend built with Python and containerized with PostgreSQL.",
        grounding_score=1.0,
        relevance_score=1.0,
        technical_quality_score=1.0,
        rationale="Test",
        assessed_difficulty=3,
        rubric_version="v2.0-canonical-5level",
        validation_details={},
    )
    q_arch = InterviewQuestion(
        id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        resume_id=resume.id,
        question_text="How would you design a caching layer for a high-throughput API?",
        category="Architecture",
        difficulty=3,
        target_entity="Redis",
        target_project=None,
        evidence_ids=[],
        evidence_text="",
        grounding_score=1.0,
        relevance_score=1.0,
        technical_quality_score=1.0,
        rationale="Test",
        assessed_difficulty=3,
        rubric_version="v2.0-canonical-5level",
        validation_details={},
    )
    q_fund = InterviewQuestion(
        id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        resume_id=resume.id,
        question_text="Explain the difference between optimistic and pessimistic locking.",
        category="Fundamentals",
        difficulty=2,
        target_entity="PostgreSQL",
        target_project=None,
        evidence_ids=[],
        evidence_text="",
        grounding_score=1.0,
        relevance_score=1.0,
        technical_quality_score=1.0,
        rationale="Test",
        assessed_difficulty=2,
        rubric_version="v2.0-canonical-5level",
        validation_details={},
    )
    db_session.add_all([q_proj, q_arch, q_fund])
    db_session.commit()

    # Create a session for the questions
    session = InterviewSession(
        id=uuid.uuid4(),
        resume_id=resume.id,
        status="IN_PROGRESS",
        current_difficulty=3,
        session_state={}
    )
    db_session.add(session)
    db_session.commit()

    # Update questions to use the session
    q_proj.session_id = session.id
    q_arch.session_id = session.id
    q_fund.session_id = session.id
    db_session.commit()

    return {
        "resume": resume,
        "session": session,
        "q_proj": q_proj,
        "q_arch": q_arch,
        "q_fund": q_fund,
    }


# --- Mock Provider Classes for Specific Test Scenarios ---

class ConfigurableMockProvider(BaseLLMProvider):
    """Mock LLM provider returning predetermined or customizable structured responses."""
    def __init__(self, responses: Optional[list] = None, raise_exc: Optional[Exception] = None):
        self.responses = responses or []
        self.raise_exc = raise_exc
        self.call_count = 0

    def generate_structured(self, prompt: str, system_instruction: str, temperature: float = 0.2) -> LLMGenerationResult:
        self.call_count += 1
        if self.raise_exc:
            raise self.raise_exc

        if self.responses:
            idx = min(self.call_count - 1, len(self.responses) - 1)
            resp = self.responses[idx]
            if isinstance(resp, Exception):
                raise resp
            return LLMGenerationResult(
                raw_content=json.dumps(resp),
                parsed_json=resp,
                provider="mock-configurable",
                model="mock-v1",
                latency_ms=12.5,
                usage={"prompt_tokens": 100, "candidates_tokens": 50}
            )

        # Default standard response
        default_resp = {
            "scores": {
                "technical_accuracy": 90.0,
                "conceptual_understanding": 85.0,
                "completeness": 80.0,
                "depth_and_specificity": 85.0,
                "practical_reasoning": 90.0,
                "evidence_alignment": 80.0,
            },
            "feedback": {
                "summary": "Strong technical explanation with clear architectural rationale.",
                "strengths": ["Accurate explanation of caching layers", "Well-reasoned trade-offs"],
                "weaknesses": ["Could elaborate on cold-start latency"],
                "missing_concepts": [],
                "key_takeaways": "Discuss fallback mechanisms for cache stampedes."
            }
        }
        return LLMGenerationResult(
            raw_content=json.dumps(default_resp),
            parsed_json=default_resp,
            provider="mock-configurable",
            model="mock-v1",
            latency_ms=12.5,
            usage={"prompt_tokens": 100, "candidates_tokens": 50}
        )


def test_no_background_refill_backup_pool_import_error(db_session: Session, sample_setup):
    """
    Test F0.2: Verify that submitting an answer with BackgroundTasks does not
    raise ImportError or AttributeError due to the removed background_refill_backup_pool function.
    
    This test verifies the fix for F0.1 where the dead background_refill_backup_pool
    function was removed and its calls were cleaned up.
    """
    q = sample_setup["q_proj"]
    session = sample_setup["session"]
    evaluator = AnswerEvaluatorService(
        default_provider=ConfigurableMockProvider()
    )
    
    # Create a BackgroundTasks instance (simulating FastAPI injection)
    background_tasks = BackgroundTasks()
    
    # This should not raise ImportError or AttributeError
    ans = evaluator.evaluate_answer(
        db=db_session,
        question_id=q.id,
        candidate_answer="On CampusBridge, we used PostgreSQL for persistent storage.",
        session_id=session.id,
        background_tasks=background_tasks
    )
    
    assert ans.status == "EVALUATED"
    assert ans.overall_score is not None
    assert ans.error_message is None
    # Verify the answer was evaluated successfully without import errors
    assert ans.status != "ERROR"


def test_all_modules_import_and_resolve():
    """
    Test F0.3: Verify that all backend modules import correctly and 
    all function-level imports resolve without ImportError or AttributeError.
    
    This test catches import-time errors and missing function definitions
    like the removed background_refill_backup_pool.
    """
    import sys
    import importlib
    import pkgutil
    from pathlib import Path
    
    # Get all Python modules in the app/services directory
    # Path is relative to the project root (where pytest is run from)
    services_path = Path("app/services")
    if not services_path.exists():
        pytest.skip("app/services not found")
    
    failed_imports = []
    failed_functions = []
    modules_checked = 0
    imports_checked = 0
    
    for module_info in pkgutil.iter_modules([str(services_path)]):
        module_name = f"app.services.{module_info.name}"
        modules_checked += 1
        try:
            module = importlib.import_module(module_name)
            # Try to access all public functions/classes
            for attr_name in dir(module):
                if not attr_name.startswith("_"):
                    attr = getattr(module, attr_name)
                    if callable(attr):
                        imports_checked += 1
                        # Just verify the function object exists and is accessible
                        _ = attr
        except ImportError as e:
            failed_imports.append(f"{module_name}: {e}")
        except AttributeError as e:
            failed_functions.append(f"{module_name}: {e}")
        except Exception as e:
            failed_imports.append(f"{module_name}: {e}")
    
    # Also test key modules that were modified
    key_modules = [
        "app.services.adaptive_selection_service",
        "app.services.evaluation.evaluator",
        "app.services.rag.rag_pipeline",
        "app.services.rag.generator",
        "app.services.question_bank_service",
        "app.services.generation_job_manager",
        "app.services.knowledge_state_service",
    ]
    
    for mod_name in key_modules:
        modules_checked += 1
        try:
            importlib.import_module(mod_name)
        except Exception as e:
            pytest.fail(f"Failed import {mod_name}: {e}")
    
    print(f"Checked {modules_checked} modules, {imports_checked} function imports")
    assert not failed_imports, f"Failed imports: {failed_imports}"
    assert not failed_functions, f"Failed function resolutions: {failed_functions}"


def test_effective_models_and_provider():
    """
    Test F0.4: Document and verify the effective provider and model configuration.
    """
    from app.core.config import settings
    
    # Effective provider
    assert settings.LLM_PROVIDER == "gemini"
    
    # Effective generation model
    generation_model = settings.GENERATION_MODEL or settings.LLM_MODEL_NAME
    assert generation_model == "gemini-3.1-flash-lite"
    
    # Effective evaluation model
    evaluation_model = settings.EVALUATION_MODEL or settings.LLM_MODEL_NAME
    assert evaluation_model == "gemini-3.1-flash-lite"
    
    # Embedding model
    assert settings.EMBEDDING_MODEL == "BAAI/bge-small-en-v1.5"
    
    # Provider is gemini (from .env)
    assert settings.LLM_PROVIDER == "gemini"
    
    # API key is set (from .env)
    assert settings.LLM_API_KEY is not None
    assert len(settings.LLM_API_KEY) > 0


def test_no_background_refill_backup_pool_in_codebase():
    """
    Test F0.1: Verify that background_refill_backup_pool is not called anywhere in the codebase.
    """
    import os
    from pathlib import Path
    
    # Search for the function name in Python files (excluding test files)
    backend_path = Path("backend/app")
    if not backend_path.exists():
        pytest.skip("backend/app not found")
    
    found_calls = []
    for py_file in backend_path.rglob("*.py"):
        if "test_" in py_file.name:
            continue
        content = py_file.read_text()
        if "background_refill_backup_pool" in content:
            found_calls.append(str(py_file))
    
    assert not found_calls, f"Found calls to removed function background_refill_backup_pool in: {found_calls}"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])