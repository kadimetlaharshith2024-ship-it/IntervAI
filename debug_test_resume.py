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

# Skills - query existing
sk_py = db.query(Skill).filter(Skill.name == 'Python').first()
sk_doc = db.query(Skill).filter(Skill.name == 'Docker').first()
sk_cpp = db.query(Skill).filter(Skill.name == 'C++').first()

if not sk_py:
    sk_py = Skill(name='Python', category='Programming Language')
    db.add(sk_py)
if not sk_doc:
    sk_doc = Skill(name='Docker', category='DevOps')
    db.add(sk_doc)
if not sk_cpp:
    sk_cpp = Skill(name='C++', category='Programming Language')
    db.add(sk_cpp)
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

# Now test has_project_evidence from adaptive selection service
PROJECT_EXP_SECTIONS = {
    'projects', 'project', 'experience', 'work_experience', 
    'employment', 'professional_experience', 'work', 'work experience'
}

resume_chunks = (
    db.query(ResumeChunk)
    .filter(ResumeChunk.resume_id == resume_id)
    .all()
)
proj_exp_chunks = [
    c for c in resume_chunks
    if (c.section and c.section.strip().lower() in PROJECT_EXP_SECTIONS) or (c.project and c.project.strip())
]
print(f'\nProject/Exp chunks: {len(proj_exp_chunks)}')
for c in proj_exp_chunks:
    print(f'  {c.section} project={c.project} text={c.chunk_text[:80]}...')

# Check relationships
relationships_list = []
rels = db.query(Relationship).filter(Relationship.resume_id == resume_id).all()
for r in rels:
    relationships_list.append({
        'source_entity': r.source_entity,
        'target_entity': r.target_entity,
        'context_entity': r.context_entity,
        'section': r.section,
        'relation_type': r.relation_type,
    })
print(f'\nRelationships: {len(relationships_list)}')
for r in relationships_list:
    src = r['source_entity']
    tgt = r['target_entity']
    ctx = r['context_entity']
    sec = r['section']
    print(f'  {src} {r["relation_type"]} {tgt} [{sec}] ctx={ctx}')

# Test has_project_evidence for specific topics
def get_topic_aliases(name: str):
    aliases = set([name.lower().strip()])
    tax_entry = CANONICAL_TAXONOMY.get(name)
    if tax_entry:
        for a in tax_entry['aliases']:
            aliases.add(a.lower())
    return list(aliases)

def has_project_evidence(name: str):
    # If name matches a project directly
    for p_name in k_state.get('projects', {}):
        if p_name.lower() == name.lower():
            return True, p_name

    aliases = get_topic_aliases(name)
    
    # 1. Check relationships linked to project context or project/experience section
    for r in relationships_list:
        src = (r.get('source_entity') or '').lower()
        tgt = (r.get('target_entity') or '').lower()
        ctx = r.get('context_entity')
        sec = (r.get('section') or '').lower()
        if any(a == src or a == tgt for a in aliases):
            if ctx or sec in PROJECT_EXP_SECTIONS:
                return True, ctx
    
    # 2. Check project/experience chunks
    for chk in proj_exp_chunks:
        chk_lower = (chk.chunk_text or '').lower()
        for a in aliases:
            if re.search(r'\b' + re.escape(a) + r'\b', chk_lower):
                return True, chk.project
    
    return False, None

# Test for C++
has_proj, proj = has_project_evidence('C++')
print(f"\nC++: has_project_evidence={has_proj}, project={proj}")

# Test for Python
has_proj, proj = has_project_evidence('Python')
print(f"Python: has_project_evidence={has_proj}, project={proj}")

# Test for Docker
has_proj, proj = has_project_evidence('Docker')
print(f"Docker: has_project_evidence={has_proj}, project={proj}")

# Test for OmniCommerce
has_proj, proj = has_project_evidence('OmniCommerce')
print(f"OmniCommerce: has_project_evidence={has_proj}, project={proj}")

db.close()