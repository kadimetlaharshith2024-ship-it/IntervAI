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

# Create resume with Python skill
resume_id = uuid4()
res = Resume(id=resume_id, filename="backend_dev.pdf", raw_text="Fullstack Developer: Python, Django, PostgreSQL")
db.add(res)
sk = Skill(canonical_name="Python", category="Language")
db.add(sk)
db.flush()

db.add(ResumeSkill(resume_id=resume_id, skill_id=sk.id, extraction_confidence=0.9))

# Add question bank questions for Python skill at difficulty 3
for i in range(5):
    q = QuestionBankQuestion(
        id=uuid4(),
        question_id=f"PYTHON_L3_{i:03d}",
        skill="Python",
        skill_id=sk.id,
        topic="Python Fundamentals",
        difficulty_level=3,
        question_type="concept",
        question=f"Test Python question {i} for difficulty 3?",
        expected_concepts=["python", "fundamentals"],
        evaluation_rubric={"accuracy": 50, "completeness": 50},
        is_active=True,
        version=1,
        source="test",
        author="test"
    )
    db.add(q)

db.commit()

# Check what's in the database
print("Skills in DB:")
for s in db.query(Skill).all():
    print(f"  Skill: id={s.id}, canonical_name={s.canonical_name}")

print("\nQuestionBankQuestions in DB:")
for q in db.query(QuestionBankQuestion).all():
    print(f"  QB: id={q.id}, question_id={q.question_id}, skill={q.skill}, difficulty={q.difficulty_level}")

# Test question bank service
qbs = QuestionBankService()
qbs._ensure_cache_loaded(db)

print("\nCache loaded:")
print(f"  canonical_index: {list(qbs._canonical_index.keys())}")
print(f"  skill_id_index: {qbs._skill_id_index}")

skill_id = qbs.resolve_skill("Python", db)
print(f"\nresolve_skill('Python') = {skill_id}")

if skill_id:
    questions = db.query(QuestionBankQuestion).filter(
        QuestionBankQuestion.skill_id == skill_id,
        QuestionBankQuestion.difficulty_level == 3,
        QuestionBankQuestion.is_active == True
    ).all()
    print(f"\nQuestions for skill_id={skill_id}, difficulty=3: {len(questions)}")
    for q in questions:
        print(f"  id={q.id}, question_id={q.question_id}")
