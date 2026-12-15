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

@pytest.fixture(scope="session", autouse=True)
def seed_test_database(test_engine):
    """Seed the test database with required skills and questions for tests."""
    from sqlalchemy.orm import sessionmaker
    from app.models.skill import Skill, SkillAlias, ResumeSkill
    from app.models.question_bank import QuestionBankQuestion
    from app.models.resume import Resume
    from app.models.project import Project
    from app.models.interview import InterviewSession
    from datetime import datetime, timezone
    
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    db = TestingSessionLocal()
    
    try:
        # Check if already seeded
        existing = db.query(QuestionBankQuestion).count()
        if existing > 100:
            print(f"Test database already seeded with {existing} questions, skipping")
            return
        
        # Required skills for tests
        test_skills = {
            "Python": "Language",
            "FastAPI": "Framework", 
            "PostgreSQL": "Database",
            "Docker": "DevOps",
            "Redis": "Database",
            "R-tree indexing": "Data Structure/Algorithm",
            "Java": "Language",
            "JavaScript": "Language",
            "TypeScript": "Language",
            "React": "Framework",
            "Spring": "Framework",
            "SQL": "Database",
            "C++": "Language",
            "Go": "Language",
        }
        
        # Create skills
        skill_objects = {}
        for skill_name, category in test_skills.items():
            skill = db.query(Skill).filter(Skill.canonical_name == skill_name).first()
            if not skill:
                skill = Skill(
                    canonical_name=skill_name,
                    display_name=skill_name.title(),
                    category=category
                )
                db.add(skill)
                db.flush()
            skill_objects[skill_name] = skill
        
        # Create questions for each skill at each difficulty (3 per skill per difficulty)
        question_templates = {
            "Python": {
                1: ["What is a Python list?", "How does Python handle memory management?", "What is the GIL in Python?"],
                2: ["How would you optimize a slow Python loop?", "Explain Python decorators with an example.", "How do you handle exceptions in Python?"],
                3: ["Implement a thread-safe cache in Python.", "Debug this Python code: {code_snippet}", "Explain Python's async/await implementation."],
                4: ["Design a Python microservice architecture.", "How would you scale a Python application horizontally?", "Architect a data pipeline in Python."],
                5: ["Analyze Python's memory fragmentation in long-running services.", "Design a distributed task queue in Python."],
            },
            "FastAPI": {
                1: ["What is FastAPI?", "How does FastAPI handle request validation?", "What are path parameters in FastAPI?"],
                2: ["How do you implement dependency injection in FastAPI?", "Explain FastAPI's background tasks.", "How do you handle WebSocket connections in FastAPI?"],
                3: ["Implement custom middleware in FastAPI.", "Debug this FastAPI route: {code_snippet}", "Optimize FastAPI response times."],
                4: ["Design a FastAPI microservice with auth.", "Architect a real-time API with FastAPI.", "Scale FastAPI with multiple workers."],
                5: ["Analyze FastAPI's performance under high concurrency.", "Design a multi-tenant FastAPI platform."],
            },
            "PostgreSQL": {
                1: ["What is PostgreSQL?", "Explain ACID in PostgreSQL.", "What is MVCC?"],
                2: ["How do you optimize a slow PostgreSQL query?", "Explain PostgreSQL indexing strategies.", "How does PostgreSQL handle concurrency?"],
                3: ["Debug this PostgreSQL deadlock: {code_snippet}", "Implement partitioning in PostgreSQL.", "Optimize PostgreSQL for write-heavy workloads."],
                4: ["Design a PostgreSQL replication topology.", "Architect a multi-region PostgreSQL deployment.", "Scale PostgreSQL with read replicas."],
                5: ["Analyze PostgreSQL's behavior during network partitions.", "Design a sharded PostgreSQL architecture."],
            },
            "Docker": {
                1: ["What is Docker?", "Explain Docker images vs containers.", "What is a Dockerfile?"],
                2: ["How do you optimize Docker image size?", "Explain multi-stage Docker builds.", "How do you manage Docker volumes?"],
                3: ["Debug this Docker build failure: {code_snippet}", "Implement a multi-container Docker Compose.", "Optimize Docker layer caching."],
                4: ["Design a Docker-based CI/CD pipeline.", "Architect a container orchestration strategy.", "Secure a Docker production deployment."],
                5: ["Analyze Docker's performance overhead in production.", "Design a custom container runtime."],
            },
            "Redis": {
                1: ["What is Redis?", "Explain Redis data structures.", "What is Redis persistence?"],
                2: ["How do you implement caching with Redis?", "Explain Redis pub/sub.", "How do you handle Redis memory management?"],
                3: ["Debug this Redis memory issue: {code_snippet}", "Implement Redis Cluster.", "Optimize Redis for high throughput."],
                4: ["Design a Redis-based distributed lock.", "Architect a Redis caching layer for microservices.", "Scale Redis with Cluster mode."],
                5: ["Analyze Redis behavior during failover.", "Design a geo-distributed Redis architecture."],
            },
            "R-tree indexing": {
                1: ["What is an R-tree?", "How does R-tree indexing work?", "What are bounding boxes in R-trees?"],
                2: ["When would you use an R-tree index?", "Explain R-tree splitting strategies.", "How do R-trees handle nearest neighbor queries?"],
                3: ["Implement an R-tree insertion algorithm.", "Debug this spatial query: {code_snippet}", "Optimize R-tree for high-dimensional data."],
                4: ["Design a spatial database with R-trees.", "Architect a geospatial indexing system.", "Scale R-trees for global datasets."],
                5: ["Analyze R-tree performance under concurrent modifications.", "Design a distributed spatial index."],
            },
        }
        
        # Add default templates for other skills
        default_templates = {
            1: ["What is {skill}?", "How does {skill} work?", "Explain the basics of {skill}."],
            2: ["How do you apply {skill} in practice?", "What are common patterns in {skill}?", "How do you debug {skill} issues?"],
            3: ["Implement a {skill} solution for {problem}.", "Optimize {skill} for performance.", "Debug this {skill} code: {{code_snippet}}"],
            4: ["Design a system using {skill}.", "Architect a {skill} architecture.", "Scale {skill} for production."],
            5: ["Analyze {skill} under extreme conditions.", "Design a next-generation {skill} platform."],
        }
        
        question_id_counter = 0
        
        for skill_name, skill_obj in skill_objects.items():
            templates = question_templates.get(skill_name, {})
            
            for difficulty in range(1, 6):
                # Get 3 questions per difficulty
                skill_questions = templates.get(difficulty, default_templates[difficulty])
                
                for i in range(min(3, len(skill_questions))):
                    question_text = skill_questions[i].format(skill=skill_name)
                    question_id = f"{skill_name.upper().replace(' ', '_').replace('.', '')}_L{difficulty}_{question_id_counter:04d}"
                    question_id_counter += 1
                    
                    q = QuestionBankQuestion(
                        question_id=question_id,
                        skill=skill_name,
                        skill_id=skill_obj.id,
                        topic=skill_name,
                        difficulty_level=difficulty,
                        question_type="concept" if difficulty <= 2 else ("design" if difficulty >= 4 else "scenario"),
                        question=question_text,
                        expected_concepts=[skill_name.lower()],
                        evaluation_rubric={"technical_accuracy": 50, "conceptual_understanding": 50},
                        is_active=True,
                        source="test_fixture",
                        author="Test Fixture",
                    )
                    db.add(q)
        
        db.commit()
        print(f"Seeded test database with questions for {len(skill_objects)} skills")
        
    except Exception as e:
        db.rollback()
        print(f"Failed to seed test database: {e}")
        raise
    finally:
        db.close()

