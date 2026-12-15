import os
os.environ['TEST_POSTGRES_URL'] = 'postgresql+psycopg2://postgres:postgres@localhost:5432/intervai_test'

from app.core.database import SessionLocal
from app.models.question_bank import QuestionBankQuestion

db = SessionLocal()
try:
    q = db.query(QuestionBankQuestion).filter(QuestionBankQuestion.skill == 'Python').first()
    print(f'Question: {q.question_id}, skill: {q.skill}, skill_id: {q.skill_id}')
    # Check all skills
    from app.models.question_bank import QuestionBankQuestion
    questions = db.query(QuestionBankQuestion).all()
    skills = set()
    for q in questions:
        skills.add((q.skill, q.skill_id))
    for s in sorted(skills):
        print(f'{s[0]} -> skill_id: {s[1]}')
finally:
    db.close()