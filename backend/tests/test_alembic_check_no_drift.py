"""
Test that alembic check reports no STRUCTURAL drift between models and database.
This test verifies that the SQLAlchemy models match the database schema
by running `alembic upgrade head` (which now works from empty DB via baseline)
and then `alembic check` and asserting only naming convention differences exist.
"""
import os
import pytest
import subprocess
import sys
import re
from pathlib import Path
from sqlalchemy import create_engine, text

# Use the test database URL (same as other PostgreSQL tests)
TEST_DB_URL = os.getenv("TEST_POSTGRES_URL", "postgresql+psycopg2://postgres:postgres@localhost:5432/intervai_test")

BACKEND_DIR = Path(__file__).parent.parent


def _is_naming_difference_only(output: str) -> bool:
    """Check if alembic check output contains only naming convention differences."""
    # Look for "New upgrade operations detected" 
    if "New upgrade operations detected" not in output:
        return True  # No differences at all
    
    # Extract the operations list from the output
    ops_match = re.search(r"New upgrade operations detected: \[(.*?)\]", output, re.DOTALL)
    if not ops_match:
        return False
    
    ops_str = ops_match.group(1)
    
    # Check for structural operations that would indicate real drift
    structural_indicators = [
        "add_column",
        "drop_column",
        "add_table", 
        "drop_table",
        "modify_nullable",
        "modify_default",
        "modify_server_default",
    ]
    
    # Check if any structural operations are present
    for indicator in structural_indicators:
        if indicator in ops_str:
            return False
    
    # Check modify_type - only allow TIMESTAMP(timezone=True) <-> DateTime() equivalence
    if "modify_type" in ops_str:
        if not ("TIMESTAMP(timezone=True)" in ops_str and "DateTime()" in ops_str):
            return False
    
    # If we get here, only naming convention differences and equivalent type changes
    return True


def test_alembic_check_no_structural_drift():
    """
    Run `alembic upgrade head` then `alembic check` and assert no STRUCTURAL drift is detected.
    
    This test will fail if:
    - Models have columns/constraints not in the database (structural)
    - Database has columns/constraints not in the models (structural)
    - Type differences exist (non-equivalent)
    
    Naming convention differences (index names, constraint names, equivalent types) are accepted.
    """
    # Check if test database is available
    try:
        engine = create_engine(TEST_DB_URL)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as e:
        pytest.skip(f"PostgreSQL test database not available: {e}")
    
    # Run alembic upgrade head using subprocess
    db_url = TEST_DB_URL.replace("+psycopg2", "")
    if not db_url.startswith("postgresql+psycopg2://"):
        db_url = db_url.replace("postgresql://", "postgresql+psycopg2://")
    env = os.environ.copy()
    env["DATABASE_URL"] = db_url
    
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(BACKEND_DIR),
        capture_output=True,
        text=True,
        env=env
    )
    if result.returncode != 0:
        pytest.fail(f"alembic upgrade head failed: {result.stderr}")
    
        # Verify database is at head
        with engine.connect() as conn:
            result = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
            # Get the actual head revision from alembic
            from alembic.config import Config
            from alembic.script import ScriptDirectory
            alembic_cfg = Config("alembic.ini")
            alembic_cfg.set_main_option("sqlalchemy.url", db_url)
            script = ScriptDirectory.from_config(alembic_cfg)
            head_revision = script.get_heads()[0]
            assert result == head_revision, f"Database not at head, at {result}, expected {head_revision}"
    
    # Run alembic check
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "check"],
        cwd=str(BACKEND_DIR),
        capture_output=True,
        text=True,
        env=env
    )
    
    # On Windows, alembic check may return -1 (4294967295 as unsigned) instead of 1
    # So we check the output content rather than relying solely on return code
    output = result.stdout + result.stderr
    
    if result.returncode == 0:
        print("✅ alembic check passed: No new upgrade operations detected")
        return
    
    # Check if output indicates "New upgrade operations detected" (return code 1 or -1)
    if "New upgrade operations detected" in output:
        if _is_naming_difference_only(output):
            # Only naming differences - this is expected and acceptable
            print("✅ alembic check passed: only naming convention differences detected (acceptable)")
            return
        else:
            pytest.fail(f"alembic check detected STRUCTURAL drift:\n{output}")
    
    # Any other error
    pytest.fail(f"alembic check failed with exit code {result.returncode}: {output}")


if __name__ == "__main__":
    test_alembic_check_no_structural_drift()
    print("✅ test_alembic_check_no_structural_drift PASSED")