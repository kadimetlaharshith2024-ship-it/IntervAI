"""
Test that alembic check reports no drift between models and database.
This test verifies that the SQLAlchemy models match the database schema
by running `alembic upgrade head` (which now works from empty DB via baseline)
and then `alembic check` and asserting it passes.
"""
import os
import pytest
from alembic.config import Config
from alembic import command
from sqlalchemy import create_engine, text

# Use the test database URL (same as other PostgreSQL tests)
TEST_DB_URL = os.getenv("TEST_POSTGRES_URL", "postgresql+psycopg2://postgres:postgres@localhost:5432/intervai_test")


def test_alembic_check_no_drift():
    """
    Run `alembic upgrade head` then `alembic check` and assert no drift is detected.
    
    This test will fail if:
    - Models have columns/constraints not in the database
    - Database has columns/constraints not in the models
    - Index differences exist
    - Type differences exist (e.g., JSON vs JSONB)
    """
    # Check if test database is available
    try:
        engine = create_engine(TEST_DB_URL)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as e:
        pytest.skip(f"PostgreSQL test database not available: {e}")
    
    # Configure alembic
    alembic_cfg = Config("alembic.ini")
    alembic_cfg.set_main_option("sqlalchemy.url", TEST_DB_URL.replace("+psycopg2", ""))
    
    # Run alembic upgrade head (baseline migration ensures this works from empty DB)
    command.upgrade(alembic_cfg, "head")
    
    # Run alembic check - this will raise SystemExit with code 1 if drift detected
    # or return normally if no drift
    try:
        command.check(alembic_cfg)
    except SystemExit as e:
        if e.code == 1:
            pytest.fail("alembic check detected drift between models and database. "
                        "Run 'alembic check' to see details.")
        raise
    except Exception as e:
        pytest.fail(f"alembic check failed with error: {e}")


if __name__ == "__main__":
    test_alembic_check_no_drift()
    print("✅ test_alembic_check_no_drift PASSED")
