import pytest
import os
from sqlalchemy import create_engine, text
from uuid import uuid4

# Guard: refuse to run against any database whose name is not intervai_test
def pytest_configure(config):
    """Check database name before running tests."""
    db_url = os.getenv("DATABASE_URL", "")
    if db_url:
        # Extract database name from URL
        # postgresql+psycopg2://user:pass@host:port/dbname
        db_name = db_url.rsplit('/', 1)[-1]
        if db_name != "intervai_test":
            pytest.exit(f"REFUSING TO RUN: DATABASE_URL points to '{db_name}', not 'intervai_test'. "
                        f"Set DATABASE_URL=postgresql+psycopg2://postgres:postgres@localhost:5432/intervai_test")

# Fixture to provide a clean test engine
@pytest.fixture(scope="session")
def test_engine():
    """Create engine for intervai_test database."""
    db_url = os.getenv("DATABASE_URL", "postgresql+psycopg2://postgres:postgres@localhost:5432/intervai_test")
    engine = create_engine(db_url)
    yield engine
    engine.dispose()

@pytest.fixture(scope="function")
def db_session(test_engine):
    """Provide a transactional session for tests."""
    from sqlalchemy.orm import sessionmaker
    from app.core.database import Base
    
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.rollback()
        db.close()

@pytest.fixture(scope="function")
def db_session(test_engine):
    """Provide a transactional session for tests."""
    from sqlalchemy.orm import sessionmaker
    from app.core.database import Base
    
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.rollback()
        db.close()

