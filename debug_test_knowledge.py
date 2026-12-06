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

# Get knowledge state
k_state = knowledge_state_service.get_or_initialize_knowledge_state(session, db)
print(f'Knowledge state projects: {list(k_state.get("projects", {}).keys())}')

# Check relationships
from app.core.canonicalizer import CANONICAL_TAXONOMY, ALIAS_INDEX
PROJECT_EXP_SECTIONS = {'projects', 'project', 'experience', 'work_experience', 'employment', 'professional_experience', 'work', 'work experience'}

resume_chunks = db.query(ResumeChunk).filter(ResumeChunk.resume_id == resume.id).all()
proj_exp_chunks = [c for c in resume_chunks if (c.section and c.section.strip().lower() in PROJECT_EXP_SECTIONS) or (c.project and c.project.strip())]
print(f'Project/Exp chunks: {len(proj_exp_chunks)}')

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
print(f'Relationships: {len(relationships_list)}')
for r in relationships_list:
    print(f'  {r["source_entity"]} {r["relation_type"]} {r["target_entity"]} [{r["section"]}] ctx={r["context_entity"]}')

# Test has_project_evidence
projects_map = k_state.get('projects', {})
print(f'Projects map: {list(projects_map.keys())}')

def get_topic_aliases(name: str):
    aliases = set([name.lower().strip()])
    tax_entry = CANONICAL_TAXONOMY.get(name)
    if tax_entry:
        for a in tax_entry['aliases']:
            aliases.add(a.lower())
    return list(aliases)

def has_project_evidence(name: str):
    for p_name in projects_map:
        if p_name.lower() == name.lower():
            return True, p_name

    aliases = get_topic_aliases(name)
    
    for r in relationships_list:
        src = (r.get('source_entity') or '').lower()
        tgt = (r.get('target_entity') or '').lower()
        ctx = r.get('context_entity')
        sec = (r.get('section') or '').lower()
        if any(a == src or a == tgt for a in aliases):
            if ctx or sec in PROJECT_EXP_SECTIONS:
                return True, ctx
    
    for chk in proj_exp_chunks:
        chk_lower = (chk.chunk_text or '').lower()
        for a in aliases:
            if re.search(r'\b' + re.escape(a) + r'\b', chk_lower):
                return True, chk.project
    
    return False, None

for topic in ['Python', 'Docker', 'C++', 'OmniCommerce']:
    has_proj, proj = has_project_evidence(topic)
    print(f'{topic}: has_project_evidence={has_proj}, project={proj}')

db.close()