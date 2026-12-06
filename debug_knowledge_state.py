from app.services.adaptive_selection_service import adaptive_selection_service
from app.services.knowledge_state_service import knowledge_state_service
from app.models.resume import Resume
from app.models.interview import InterviewSession
from app.models.skill import Skill, ResumeSkill
from app.models.relationship import Relationship
from app.models.rag import ResumeChunk
from app.core.database import SessionLocal
import uuid

db = SessionLocal()

resume_id = uuid.uuid4()
session_id = uuid.uuid4()

res = Resume(
    id=resume_id,
    filename='test_resume.pdf',
    raw_text='SKILLS: Python, Docker, C++\nPROJECTS:\nOmniCommerce: Built high-throughput backend in Python and Docker.'
)
sess = InterviewSession(
    id=session_id,
    resume_id=resume_id,
    status='IN_PROGRESS',
    current_difficulty=3,
    session_state={}
)
db.add_all([res, sess])

sk_py = Skill(name='Python', category='Programming Language')
sk_doc = Skill(name='Docker', category='DevOps')
sk_cpp = Skill(name='C++', category='Programming Language')
db.add_all([sk_py, sk_doc, sk_cpp])
db.flush()

db.add_all([
    ResumeSkill(resume_id=resume_id, skill_id=sk_py.id, extraction_confidence=0.95),
    ResumeSkill(resume_id=resume_id, skill_id=sk_doc.id, extraction_confidence=0.95),
    ResumeSkill(resume_id=resume_id, skill_id=sk_cpp.id, extraction_confidence=0.95),
])

r1 = Relationship(
    resume_id=resume_id,
    source_entity='OmniCommerce',
    relation_type='BUILT_WITH',
    target_entity='Python',
    section='Projects',
    context_entity='OmniCommerce',
    evidence_text='OmniCommerce built with Python'
)
r2 = Relationship(
    resume_id=resume_id,
    source_entity='OmniCommerce',
    relation_type='CONTAINERIZED_WITH',
    target_entity='Docker',
    section='Projects',
    context_entity='OmniCommerce',
    evidence_text='Containerized OmniCommerce using Docker'
)
c_proj = ResumeChunk(
    resume_id=resume_id,
    chunk_id='chk_proj_1',
    section='Projects',
    project='OmniCommerce',
    chunk_text='OmniCommerce: Distributed backend built with Python and containerized with Docker.',
    embedding_model='text-embedding-3-small'
)
c_skills = ResumeChunk(
    resume_id=resume_id,
    chunk_id='chk_skills_1',
    section='Skills',
    chunk_text='Languages: Python, Docker, C++',
    embedding_model='text-embedding-3-small'
)
db.add_all([r1, r2, c_proj, c_skills])
db.commit()

# Initialize knowledge state
k_state = knowledge_state_service.initialize_knowledge_state(sess, db)
print('Topics:')
for t_name, t_val in k_state.get('topics', {}).items():
    is_ass = t_val.get('is_assessable')
    topic_type = t_val.get('topic_type')
    coverage = t_val.get('coverage_status')
    print(f'  {t_name}: is_assessable={is_ass}, topic_type={topic_type}, coverage={coverage}')

db.close()