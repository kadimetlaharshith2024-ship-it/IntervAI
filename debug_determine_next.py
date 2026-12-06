import sys
sys.path.insert(0, '.')
from app.services.adaptive_selection_service import adaptive_selection_service
from app.services.knowledge_state_service import knowledge_state_service
from app.models.resume import Resume
from app.models.interview import InterviewSession
from app.models.skill import Skill, ResumeSkill
from app.models.relationship import Relationship
from app.models.rag import ResumeChunk
from app.core.database import SessionLocal
from app.core.canonicalizer import CANONICAL_TAXONOMY, ALIAS_INDEX
import uuid
import re

db = SessionLocal()

# Find the test resume
resume = db.query(Resume).filter(Resume.raw_text.like('%OmniCommerce%')).first()
if not resume:
    print('No test resume found')
    db.close()
    exit()

print(f'Resume: {resume.id}')

# Find its session
session = db.query(InterviewSession).filter(InterviewSession.resume_id == resume.id).first()
if not session:
    print('No session found')
    db.close()
    exit()

print(f'Session: {session.id}')

# Call determine_next_question_target with some debugging
from app.services.adaptive_selection_service import AdaptiveSelectionConfig

config = AdaptiveSelectionConfig()
print(f'config.skills_questions_count = {config.skills_questions_count}')
print(f'config.project_questions_count = {config.project_questions_count}')
print(f'config.default_max_session_questions = {config.default_max_session_questions}')

# Now call the method
sel1 = adaptive_selection_service.determine_next_question_target(session.id, db)
print(f'\\nFirst selection: {sel1.target_topic}')
print(f'  strategy: {sel1.strategy}')
print(f'  target_entity: {sel1.target_entity}')
print(f'  target_project: {sel1.target_project}')
print(f'  category: {sel1.category}')
print(f'  rationale: {sel1.rationale}')

db.close()