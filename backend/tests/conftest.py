import os
from typing import Iterator
from urllib.parse import urlparse

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

TEST_DB_NAME = "intervai_test"


def extract_db_name(db_url: str) -> str:
    parsed = urlparse(db_url)
    return parsed.path.lstrip("/")


def resolve_database_url() -> str:
    env_url = os.getenv("DATABASE_URL")
    if env_url:
        return env_url

    # Fall back to Settings so a .env pointing at the real DB is still caught.
    from app.core.config import settings

    return settings.DATABASE_URL


def pytest_configure(config: pytest.Config) -> None:
    """Refuse to run tests unless the resolved database is intervai_test."""
    db_url = resolve_database_url()
    db_name = extract_db_name(db_url)
    print(f"[pytest-db-guard] Target database: {db_name or '<empty>'}")

    if db_name != TEST_DB_NAME:
        pytest.exit(
            f"REFUSING TO RUN: configured database is '{db_name or '<empty>'}', "
            f"not '{TEST_DB_NAME}'. "
            "Set DATABASE_URL=postgresql+psycopg2://postgres:postgres@localhost:5432/intervai_test",
            returncode=1,
        )


@pytest.fixture(scope="session")
def test_engine() -> Iterator[Engine]:
    """Create SQLAlchemy engine for the verified test database."""
    db_url = resolve_database_url()
    db_name = extract_db_name(db_url)
    if db_name != TEST_DB_NAME:
        pytest.exit(
            f"REFUSING TO CONNECT: expected '{TEST_DB_NAME}', got '{db_name or '<empty>'}'",
            returncode=1,
        )

    engine = create_engine(db_url)
    from app.models import Base
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture(scope="function")
def db_session(test_engine: Engine) -> Iterator[Session]:
    """Provide a transactional database session that always rolls back."""
    testing_session_local = sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=test_engine,
    )
    db = testing_session_local()
    try:
        yield db
    finally:
        db.rollback()
        db.close()


def seed_minimal_question_bank(db: Session) -> None:
    """Seed 3 synthetic skills x L1-L4 into an isolated test DB session."""
    from uuid import uuid4
    from app.models.question_bank import QuestionBankQuestion
    from app.models.skill import Skill

    specs = [
        ("synth_lang_a", "SynthLangA", "Language"),
        ("synth_fw_b", "SynthFwB", "Framework"),
        ("synth_db_c", "SynthDbC", "Database"),
    ]
    for key, display, category in specs:
        skill = db.query(Skill).filter(Skill.canonical_name == key).first()
        if skill is None:
            skill = Skill(canonical_name=key, display_name=display, category=category)
            db.add(skill)
            db.flush()
        for lvl in (1, 2, 3, 4):
            exists_q = db.query(QuestionBankQuestion.id).filter(
                QuestionBankQuestion.skill_id == skill.id,
                QuestionBankQuestion.difficulty_level == lvl,
            ).first()
            if exists_q is None:
                db.add(QuestionBankQuestion(
                    id=uuid4(),
                    question_id=f"SYNTH_{key.upper()}_L{lvl}_{uuid4().hex[:6]}",
                    skill=key,
                    skill_id=skill.id,
                    topic="Core",
                    difficulty_level=lvl,
                    question_type="concept",
                    question=f"In {display}, how would you handle level {lvl} behavior?",
                    expected_concepts=["design"],
                    key_points=["Explain mechanism", "Mention trade-off"],
                    is_active=True,
                    source="synthetic_test",
                ))
    db.flush()


@pytest.fixture(scope="session", autouse=True)
def isolate_fallback_log(tmp_path_factory):
    """Redirect fallback JSONL writes during pytest runs so tracked log files stay clean."""
    from app.services import fallback_logging

    original_file = fallback_logging.FALLBACK_LOG_FILE
    temp_dir = tmp_path_factory.mktemp("fallback_logs")
    fallback_logging.FALLBACK_LOG_FILE = temp_dir / "fallback_log.jsonl"
    try:
        yield
    finally:
        fallback_logging.FALLBACK_LOG_FILE = original_file


