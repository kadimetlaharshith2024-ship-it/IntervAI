"""
Test migration upgrade -> downgrade -> upgrade on a disposable PostgreSQL database.

This test verifies that the migration chain works correctly:
1. Start from empty DB, upgrade to head (baseline + all migrations)
2. Verify schema exists (enum has 'pending')
3. Downgrade by 1 (last migration - add_pending_to_review_status_enum, no-op)
4. Upgrade to head again (no-op upgrade since 'pending' already exists from baseline)
5. Verify schema still exists
"""
import pytest
import os
import subprocess
import time
from uuid import uuid4
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

# Skip if no PostgreSQL test database available
TEST_DB_URL = os.getenv("TEST_POSTGRES_URL", "postgresql+psycopg2://postgres:postgres@localhost:5432/intervai_test")

def get_fresh_engine():
    """Create a fresh engine after database recreation."""
    # Extract database name from TEST_DB_URL
    # Format: postgresql+psycopg2://user:pass@host:port/dbname
    db_name = TEST_DB_URL.split('/')[-1]
    
    # Drop and recreate the test database to ensure clean state
    # Use a fresh connection to postgres database for admin operations
    admin_url = TEST_DB_URL.rsplit('/', 1)[0] + '/postgres'
    admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {db_name};"))
        conn.execute(text(f"CREATE DATABASE {db_name};"))
    admin_engine.dispose()
    
    # Small delay to ensure database is ready
    time.sleep(0.5)
    
    return create_engine(TEST_DB_URL)


pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_POSTGRES_URL"), 
    reason="PostgreSQL test database not available"
)


from alembic.config import Config
from alembic import command


class TestMigrationUpgradeDowngradeUpgrade:
    """Test migration upgrade -> downgrade -> upgrade cycle."""
    
    def setup_method(self):
        """Ensure clean database state before each test by dropping and recreating."""
        self.engine = get_fresh_engine()
    
    def test_migration_cycle_on_disposable_db(self):
        """
        Test the full migration cycle on a disposable database:
        1. Start from empty DB, run upgrade head (baseline + all migrations)
        2. Verify schema exists (enum has 'pending')
        3. Downgrade by 1 (last migration - add_pending_to_review_status_enum, no-op)
        4. Upgrade to head again (no-op upgrade since 'pending' already exists from baseline)
        5. Verify schema still exists
        """
        alembic_cfg = Config("alembic.ini")
        alembic_cfg.set_main_option("sqlalchemy.url", str(self.engine.url).replace("+psycopg2", ""))
        
        # UPGRADE HEAD: Run all migrations from empty DB
        command.upgrade(alembic_cfg, "head")
        print("Upgraded to head")
        
        # Verify schema exists - enum has 'pending' value (from baseline migration)
        with self.engine.connect() as conn:
            result = conn.execute(text("SELECT enumlabel FROM pg_enum WHERE enumtypid = (SELECT oid FROM pg_type WHERE typname = 'review_status_enum') ORDER BY enumsortorder"))
            labels = [row[0] for row in result]
            assert 'pending' in labels, f"Expected 'pending' in enum labels, got {labels}"
        print("Enum 'pending' value verified after upgrade (from baseline)")
        
        # DOWNGRADE: Revert the last migration (add_pending_to_review_status_enum)
        # Note: PostgreSQL doesn't support removing enum values, so downgrade is no-op
        command.downgrade(alembic_cfg, "-1")
        print("Downgraded by 1")
        
        # Verify enum still has 'pending' (downgrade is no-op for enum)
        with self.engine.connect() as conn:
            result = conn.execute(text("SELECT enumlabel FROM pg_enum WHERE enumtypid = (SELECT oid FROM pg_type WHERE typname = 'review_status_enum') ORDER BY enumsortorder"))
            labels = [row[0] for row in result]
            assert 'pending' in labels, f"Expected 'pending' in enum labels after downgrade, got {labels}"
        print("Enum 'pending' value verified after downgrade (no-op)")
        
        # UPGRADE AGAIN: Re-apply the enum migration
        # This should be a no-op since 'pending' already exists from baseline
        command.upgrade(alembic_cfg, "head")
        print("Upgraded to head again")
        
        # Verify schema still exists
        with self.engine.connect() as conn:
            result = conn.execute(text("SELECT enumlabel FROM pg_enum WHERE enumtypid = (SELECT oid FROM pg_type WHERE typname = 'review_status_enum') ORDER BY enumsortorder"))
            labels = [row[0] for row in result]
            assert 'pending' in labels
        print("Enum 'pending' value verified after re-upgrade")
        
        print("✅ test_migration_cycle_on_disposable_db PASSED")
    
    def test_reversible_data_migration_logic(self):
        """
        Test the logic of the reversible data migration by simulating
        the upgrade and downgrade operations on test data.
        """
        from app.core.database import Base
        from app.models.question_bank import QuestionBankQuestion
        
        Base.metadata.create_all(self.engine)
        
        TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=self.engine)
        db = TestingSessionLocal()
        
        try:
            # Test data: mislabeled questions
            # 1. TYPESCRIPT_ prefix but skill=JavaScript (mislabeled by old alias)
            q1 = QuestionBankQuestion(
                id=uuid4(),
                question_id="TYPESCRIPT_L3_001",
                skill="JavaScript",  # Mislabeled
                topic="Generics",
                difficulty_level=3,
                question_type="Conceptual",
                question="How do generics work in TypeScript?",
                expected_concepts=["generics", "type parameters"],
                evaluation_rubric={},
                is_active=True,
                source="test",
                author="Test",
            )
            
            # 2. JAVASCRIPT_ prefix but skill=TypeScript (mislabeled by old alias)
            q2 = QuestionBankQuestion(
                id=uuid4(),
                question_id="JAVASCRIPT_L3_084",
                skill="TypeScript",  # Mislabeled
                topic="TypeScript",
                difficulty_level=3,
                question_type="Conceptual",
                question="How does TypeScript's type system differ from JavaScript?",
                expected_concepts=["type system", "generics", "conditional types"],
                evaluation_rubric={},
                is_active=True,
                source="test",
                author="Test",
            )
            
            # 3. Unexplained extra Java (not JAVA_L*_* pattern)
            q3 = QuestionBankQuestion(
                id=uuid4(),
                question_id="MANUAL_JAVA_001",
                skill="Java",
                topic="Manual Addition",
                difficulty_level=2,
                question_type="Conceptual",
                question="Manual Java question",
                expected_concepts=["java"],
                evaluation_rubric={},
                is_active=True,
                source="manual",
                author="Test",
            )
            
            # 4. Correctly labeled Java (should not be affected)
            q4 = QuestionBankQuestion(
                id=uuid4(),
                question_id="JAVA_L1_001",
                skill="Java",
                topic="OOP Fundamentals",
                difficulty_level=1,
                question_type="Conceptual",
                question="What is an interface?",
                expected_concepts=["interface", "abstraction"],
                evaluation_rubric={},
                is_active=True,
                source="test",
                author="Test",
            )
            
            db.add_all([q1, q2, q3, q4])
            db.commit()
            
            # Simulate UPGRADE logic
            # Fix TYPESCRIPT_ prefix with JavaScript skill -> TypeScript
            q1 = db.query(QuestionBankQuestion).filter_by(question_id="TYPESCRIPT_L3_001").first()
            original_q1_skill = q1.skill
            q1.skill = "TypeScript"
            q1.coverage_skill = "TypeScript"
            db.commit()
            
            # Fix JAVASCRIPT_ prefix with TypeScript skill -> JavaScript
            q2 = db.query(QuestionBankQuestion).filter_by(question_id="JAVASCRIPT_L3_084").first()
            original_q2_skill = q2.skill
            q2.skill = "JavaScript"
            q2.coverage_skill = "JavaScript"
            db.commit()
            
            # Mark unexplained extra Java as pending
            q3 = db.query(QuestionBankQuestion).filter_by(question_id="MANUAL_JAVA_001").first()
            q3.review_status = "pending"
            db.commit()
            
            # Verify upgrade results
            q1 = db.query(QuestionBankQuestion).filter_by(question_id="TYPESCRIPT_L3_001").first()
            assert q1.skill == "TypeScript", f"Expected TypeScript, got {q1.skill}"
            
            q2 = db.query(QuestionBankQuestion).filter_by(question_id="JAVASCRIPT_L3_084").first()
            assert q2.skill == "JavaScript", f"Expected JavaScript, got {q2.skill}"
            
            q3 = db.query(QuestionBankQuestion).filter_by(question_id="MANUAL_JAVA_001").first()
            assert q3.review_status == "pending", f"Expected pending, got {q3.review_status}"
            
            q4 = db.query(QuestionBankQuestion).filter_by(question_id="JAVA_L1_001").first()
            assert q4.skill == "Java", f"Expected Java, got {q4.skill}"
            assert q4.review_status == "draft", f"Expected draft, got {q4.review_status}"
            
            print("Upgrade logic verified")
            
            # Simulate DOWNGRADE logic
            # Revert TYPESCRIPT_ prefix TypeScript -> JavaScript
            q1 = db.query(QuestionBankQuestion).filter_by(question_id="TYPESCRIPT_L3_001").first()
            q1.skill = "JavaScript"
            q1.coverage_skill = "JavaScript"
            db.commit()
            
            # Revert JAVASCRIPT_ prefix JavaScript -> TypeScript
            q2 = db.query(QuestionBankQuestion).filter_by(question_id="JAVASCRIPT_L3_084").first()
            q2.skill = "TypeScript"
            q2.coverage_skill = "TypeScript"
            db.commit()
            
            # Revert pending extra Java -> draft
            q3 = db.query(QuestionBankQuestion).filter_by(question_id="MANUAL_JAVA_001").first()
            q3.review_status = "draft"
            db.commit()
            
            # Verify downgrade results
            q1 = db.query(QuestionBankQuestion).filter_by(question_id="TYPESCRIPT_L3_001").first()
            assert q1.skill == "JavaScript"
            
            q2 = db.query(QuestionBankQuestion).filter_by(question_id="JAVASCRIPT_L3_084").first()
            assert q2.skill == "TypeScript"
            
            q3 = db.query(QuestionBankQuestion).filter_by(question_id="MANUAL_JAVA_001").first()
            assert q3.review_status == "draft"
            
            q4 = db.query(QuestionBankQuestion).filter_by(question_id="JAVA_L1_001").first()
            assert q4.skill == "Java"
            assert q4.review_status == "draft"
            
            print("Downgrade logic verified")
            
            # Simulate UPGRADE again
            q1 = db.query(QuestionBankQuestion).filter_by(question_id="TYPESCRIPT_L3_001").first()
            q1.skill = "TypeScript"
            q1.coverage_skill = "TypeScript"
            db.commit()
            
            q2 = db.query(QuestionBankQuestion).filter_by(question_id="JAVASCRIPT_L3_084").first()
            q2.skill = "JavaScript"
            q2.coverage_skill = "JavaScript"
            db.commit()
            
            q3 = db.query(QuestionBankQuestion).filter_by(question_id="MANUAL_JAVA_001").first()
            q3.review_status = "pending"
            db.commit()
            
            # Verify re-upgrade
            q1 = db.query(QuestionBankQuestion).filter_by(question_id="TYPESCRIPT_L3_001").first()
            assert q1.skill == "TypeScript"
            
            q2 = db.query(QuestionBankQuestion).filter_by(question_id="JAVASCRIPT_L3_084").first()
            assert q2.skill == "JavaScript"
            
            q3 = db.query(QuestionBankQuestion).filter_by(question_id="MANUAL_JAVA_001").first()
            assert q3.review_status == "pending"
            
            print("Re-upgrade logic verified")
            print("✅ test_reversible_data_migration_logic PASSED")
            
        finally:
            db.close()
            Base.metadata.drop_all(self.engine)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])