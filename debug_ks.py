import sys
sys.path.insert(0, '.')
from app.services.knowledge_state_service import knowledge_state_service
from app.models.resume import Resume
from app.models.interview import InterviewSession
from app.core.database import SessionLocal
import uuid

db = SessionLocal()
resume = db.query(Resume).first()
session_id = uuid.uuid4()
sess = InterviewSession(id=session_id, resume_id=resume.id, status='IN_PROGRESS', current_difficulty=3, session_state={})
db.add(sess)
db.commit()

k_state = knowledge_state_service.initialize_knowledge_state(sess, db)
print('Topics:')
for t_name, t_val in k_state.get('topics', {}).items():
    is_ass = t_val.get('is_assessable')
    topic_type = t_val.get('topic_type')
    coverage = t_val.get('coverage_status')
    has_proj = t_val.get('has_project_evidence', False)
    print(f'  {t_name}: is_assessable={is_ass}, type={topic_type}, coverage={coverage}, has_proj={has_proj}')

print('Projects:', list(k_state.get('projects', {}).keys()))
db.close()