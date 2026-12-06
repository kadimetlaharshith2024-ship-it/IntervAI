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
import uuid

db = SessionLocal()

# Find existing resume with skills
resume = db.query(Resume).first()
if not resume:
    print('No resume found')
    db.close()
    exit()

print(f'Resume: {resume.id}')

# Create session
session_id = uuid.uuid4()
sess = InterviewSession(
    id=session_id,
    resume_id=resume.id,
    status='IN_PROGRESS',
    current_difficulty=3,
    session_state={}
)
db.add(sess)
db.commit()

# Initialize knowledge state
k_state = knowledge_state_service.initialize_knowledge_state(sess, db)
print('Topics:')
for t_name, t_val in k_state.get('topics', {}).items():
    is_ass = t_val.get('is_assessable')
    topic_type = t_val.get('topic_type')
    coverage = t_val.get('coverage_status')
    print(f'  {t_name}: is_assessable={is_ass}, topic_type={topic_type}, coverage={coverage}')

# Now check what adaptive selection sees
from app.core.canonicalizer import CANONICAL_TAXONOMY, ALIAS_INDEX
import re

PROJECT_EXP_SECTIONS = {
    'projects', 'project', 'experience', 'work_experience', 
    'employment', 'professional_experience', 'work', 'work experience'
}

resume_chunks = (
    db.query(ResumeChunk)
    .filter(ResumeChunk.resume_id == resume.id)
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
rels = db.query(Relationship).filter(Relationship.resume_id == resume.id).all()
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
        for a in tax_entry["aliases"]:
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
            if re.search(r"\b" + re.escape(a) + r"\b", chk_lower):
                return True, chk.project
    
    return False, None

# Test for C++
has_proj, proj = has_project_evidence('C++')
print(f"\nC++: has_project_evidence={has_proj}, project={proj}")

# Test for Python
has_proj, proj = has_project_evidence('Python')
print(f"Python: has_project_evidence={has_proj}, project={proj}")

# Test for Java
has_proj, proj = has_project_evidence('Java')
print(f"Java: has_project_evidence={has_proj}, project={proj}")

db.close()