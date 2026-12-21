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

