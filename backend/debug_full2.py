import pytest
from uuid import uuid4
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import StaticPool
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.types import ARRAY

compiles(ARRAY, "sqlite")(lambda type_, compiler, **kw: "JSON")

from app.models.interview import Base, InterviewSession, InterviewQuestion, InterviewAnswer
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
db.add_all(skills)
db.flush()

for sk in skills:
    db.add(ResumeSkill(resume_id=resume_id, skill_id=sk.id, extraction_confidence=0.92))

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
            db.add(q)
db.commit()

# Now test the session_service.create_session
print("Creating session...")
sess = session_service.create_session(
    resume_id=resume_id,
    db=db,
    initial_difficulty=3
)

print(f"Session created: {sess.id}")
print(f"Session state keys: {list(sess.session_state.keys()) if sess.session_state else 'None'}")

# Check for prefetched_question
prefetched = (sess.session_state or {}).get("prefetched_question")
print(f"Prefetched question: {prefetched}")

# Check for prefetch_in_flight
prefetch_in_flight = (sess.session_state or {}).get("prefetch_in_flight")
print(f"Prefetch in flight: {prefetch_in_flight}")

# Now add 3 pre-existing questions (Q1, Q2, Q3) with answers
q1 = InterviewQuestion(
    id=uuid4(),
    resume_id=resume_id,
    session_id=sess.id,
    question_text="What is a Python decorator and how does it work?",
    category="Language Feature",
    difficulty=2,
    target_project=None,
    target_entity="Python",
    evidence_text="Python decorators allow modifying function behavior.",
    slot_status="READY",
    slot_position=1,
)
q2 = InterviewQuestion(
    id=uuid4(),
    resume_id=resume_id,
    session_id=sess.id,
    question_text="How do you handle database migrations in FastAPI with SQLAlchemy?",
    category="Framework",
    difficulty=3,
    target_project=None,
    target_entity="FastAPI",
    evidence_text="FastAPI integrates with SQLAlchemy for database operations.",
    slot_status="READY",
    slot_position=2,
)
q3 = InterviewQuestion(
    id=uuid4(),
    resume_id=resume_id,
    session_id=sess.id,
    question_text="How did you configure Redis distributed locking in PaymentGateway to handle high concurrency?",
    category="Architecture",
    difficulty=3,
    target_project="PaymentGateway",
    target_entity="Redis",
    evidence_text="Implemented distributed Redis locking preventing double payments under 10k RPS load.",
    slot_status="READY",
    slot_position=3,
)
db.add_all([q1, q2, q3])
db.flush()

# Add answers to all pre-existing questions
for q in [q1, q2, q3]:
    ans = InterviewAnswer(
        question_id=q.id,
        session_id=sess.id,
        candidate_answer=f"Answer for {q.question_text[:30]}...",
        overall_score=7.5,
        status="EVALUATED"
    )
    db.add(ans)
db.commit()

# Now check session state
print(f"\nSession state after adding questions:")
print(f"Session state keys: {list(sess.session_state.keys()) if sess.session_state else 'None'}")

# Refresh session
db.refresh(sess)
prefetched = (sess.session_state or {}).get("prefetched_question")
print(f"Prefetched question after adding Q1-Q3: {prefetched}")

prefetch_in_flight = (sess.session_state or {}).get("prefetch_in_flight")
print(f"Prefetch in flight: {prefetch_in_flight}")

# Now try to get next question
print("\n--- Calling select_and_generate_next_question ---")
resp = session_service.select_and_generate_next_question(sess.id, db)
print(f"Response status: {resp.status}")
print(f"Response question_text: {resp.question_text[:80] if resp.question_text else 'None'}")
print(f"Response target_entity: {resp.target_entity}")
print(f"Response category: {resp.category}")
