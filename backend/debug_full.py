import pytest
from uuid import uuid4
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import StaticPool
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.types import ARRAY

compiles(ARRAY, "sqlite")(lambda type_, compiler, **kw: "JSON")

from app.models.interview import Base, InterviewSession, InterviewQuestion
from app.models.resume import Resume
from app.models.skill import Skill, ResumeSkill
from app.models.rag import ResumeChunk
from app.models.question_bank import QuestionBankQuestion
from app.services.question_bank_service import QuestionBankService
from app.services.session_service import session_service
from app.services.adaptive_selection_service import adaptive_selection_engine
from app.schemas.question_bank import QuestionBankSelectionRequest
from uuid import uuid4

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
    echo=False
)
Base.metadata.create_all(engine)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
db = TestingSessionLocal()

# Recreate the test fixture exactly
resume_id = uuid4()
res = Resume(
    id=resume_id,
    filename="engineer_resume.pdf",
    raw_text="Full-stack engineer. Python, FastAPI, PostgreSQL, Docker, Redis. Built PaymentGateway."
)
db.add(res)
db.flush()

skills = [
    Skill(id=501, canonical_name="Python", category="Language"),
    Skill(id=502, canonical_name="FastAPI", category="Framework"),
    Skill(id=503, canonical_name="PostgreSQL", category="Database"),
    Skill(id=504, canonical_name="Docker", category="Tool/DevOps"),
    Skill(id=505, canonical_name="Redis", category="Database"),
]
db_session = db
db_session.add_all(skills)
db_session.flush()

for sk in skills:
    db_session.add(ResumeSkill(resume_id=resume_id, skill_id=sk.id, extraction_confidence=0.92))

# Add question bank questions for each skill at each difficulty (3 per skill per difficulty)
from app.models.question_bank import QuestionBankQuestion
import itertools

question_id_counter = 0
skill_names = ["Python", "FastAPI", "PostgreSQL", "Docker", "Redis"]
skill_ids = {sk.canonical_name: sk.id for sk in skills}

for skill_name in skill_names:
    skill_id = skill_ids[skill_name]
    for difficulty in range(1, 6):
        for i in range(3):  # 3 questions per skill per difficulty
            question_id = f"{skill_name.upper()}_L{difficulty}_{question_id_counter:04d}"
            question_id_counter += 1
            
            q = QuestionBankQuestion(
                question_id=question_id,
                skill=skill_name,
                skill_id=skill_id,
                topic=skill_name,
                difficulty_level=difficulty,
                question_type="concept" if difficulty <= 2 else ("design" if difficulty >= 4 else "scenario"),
                question=f"Test question {question_id_counter} for {skill_name} at difficulty {difficulty}?",
                expected_concepts=[skill_name.lower()],
                evaluation_rubric={"accuracy": 50, "conceptual_understanding": 50},
                is_active=True,
                version=1,
                source="test_fixture",
                author="Test Fixture",
            )
            db_session.add(q)
db_session.commit()

# Now test the session_service.create_session
print("Creating session...")
sess = session_service.create_session(
    resume_id=resume_id,
    db=db_session,
    initial_difficulty=3
)

print(f"Session created: {sess.id}")
print(f"Session state: {sess.session_state}")

# Check question_plan
question_plan = (sess.session_state or {}).get("question_plan")
print(f"\nQuestion plan: {question_plan}")

if question_plan:
    for i, qp in enumerate(question_plan):
        print(f"  Q{i+1}: type={qp.get('question_type')}, skill={qp.get('target_entity')}, diff={qp.get('difficulty')}")
