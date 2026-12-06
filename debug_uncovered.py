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

topics_map = k_state.get('topics', {})
print('\\nAll topics in knowledge state:')
for t_name, t_val in topics_map.items():
    is_ass = t_val.get('is_assessable')
    topic_type = t_val.get('topic_type')
    coverage = t_val.get('coverage_status')
    asked = t_val.get('questions_asked_count', 0)
    evaled = t_val.get('answers_evaluated_count', 0)
    print(f'  {t_name}: is_assessable={is_ass}, topic_type={topic_type}, coverage={coverage}, asked={asked}, evaled={evaled}')

# Now trace through _get_uncovered_topic_result logic
from app.schemas.knowledge_state import TopicCoverageStatus

PROJECT_EXP_SECTIONS = {'projects', 'project', 'experience', 'work_experience', 'employment', 'professional_experience', 'work', 'work experience'}

resume_chunks = db.query(ResumeChunk).filter(ResumeChunk.resume_id == resume.id).all()
proj_exp_chunks = [c for c in resume_chunks if (c.section and c.section.strip().lower() in PROJECT_EXP_SECTIONS) or (c.project and c.project.strip())]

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

projects_map = k_state.get('projects', {})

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

# Trace _get_uncovered_topic_result
skills_questions_count = 3
total_questions_asked = 0

def is_skills_phase():
    return total_questions_asked < skills_questions_count

print(f'\\nis_skills_phase() = {is_skills_phase()}')

uncovered_topics = []
for t_name, t_val in topics_map.items():
    if not t_val.get('is_assessable', False):
        continue
    
    # Skip junk
    JUNK_TOPIC_BLOCKLIST = {
        'general', 'unknown', 'other', 'misc', 'miscellaneous', 'various', 'multiple', 'several',
        'few', 'many', 'lots', 'lot', 'etc', 'and', 'or', 'the', 'a', 'an', 'in', 'on', 'at', 'to',
        'for', 'of', 'with', 'by', 'from', 'as', 'is', 'was', 'were', 'be', 'been', 'being', 'have',
        'has', 'had', 'do', 'does', 'did', 'will', 'would', 'could', 'should', 'may', 'might', 'must',
        'can', 'shall', 'about', 'into', 'over', 'under', 'after', 'before', 'during', 'while', 'since',
        'until', 'when', 'where', 'why', 'how', 'what', 'which', 'who', 'whom', 'whose', 'that', 'this',
        'these', 'those', 'there', 'here', 'then', 'now', 'today', 'yesterday', 'tomorrow', 'week', 'month',
        'year', 'day', 'time', 'way', 'thing', 'things', 'part', 'parts', 'side', 'sides', 'end', 'ends',
        'beginning', 'middle', 'left', 'right', 'top', 'bottom', 'front', 'back', 'inside', 'outside',
        'above', 'below', 'between', 'among', 'around', 'through', 'across', 'along', 'against', 'without',
        'within', 'beyond', 'except', 'unless', 'whether', 'either', 'neither', 'both', 'each', 'every',
        'all', 'any', 'some', 'most', 'more', 'less', 'few', 'many', 'several', 'such', 'own', 'same',
        'different', 'other', 'another', 'next', 'last', 'first', 'second', 'third', 'fourth', 'fifth',
        'new', 'old', 'latest', 'recent', 'previous', 'current', 'future', 'past', 'present', 'modern',
        'classic', 'standard', 'custom', 'default', 'basic', 'advanced', 'simple', 'complex', 'easy',
        'hard', 'difficult', 'fast', 'slow', 'quick', 'rapid', 'steady', 'stable', 'volatile', 'dynamic',
        'static', 'fixed', 'variable', 'constant', 'random', 'specific', 'general', 'particular', 'common',
        'rare', 'unique', 'normal', 'typical', 'average', 'mean', 'median', 'mode', 'range', 'scope',
        'scale', 'level', 'degree', 'extent', 'magnitude', 'intensity', 'frequency', 'duration', 'period',
        'interval', 'cycle', 'phase', 'stage', 'step', 'point', 'moment', 'instant', 'second', 'minute',
        'hour', 'day', 'week', 'month', 'year', 'decade', 'century', 'millennium', 'era', 'age', 'epoch',
        'period', 'season', 'quarter', 'semester', 'trimester', 'annual', 'monthly', 'weekly', 'daily',
        'hourly', 'minute', 'second', 'millisecond', 'microsecond', 'nanosecond', 'picosecond', 'femtosecond',
        'attosecond', 'zeptosecond', 'yoctosecond',
    }
    
    if t_name.lower() in JUNK_TOPIC_BLOCKLIST:
        continue
    
    # Phase filtering
    has_proj, proj = has_project_evidence(t_name)
    if is_skills_phase() and has_proj:
        print(f'  SKIPPING {t_name} - has project evidence in skills phase')
        continue
    if not is_skills_phase() and not has_proj:
        print(f'  SKIPPING {t_name} - no project evidence in projects phase')
        continue
    
    asked_count = t_val.get('questions_asked_count', 0)
    eval_count = t_val.get('answers_evaluated_count', 0)
    cov_status = t_val.get('coverage_status')
    if (
        eval_count == 0
        and asked_count == 0
        and cov_status in [TopicCoverageStatus.NOT_CONSIDERED.value, TopicCoverageStatus.SELECTED.value]
    ):
        uncovered_topics.append((t_name, t_val))

print(f'\\nUncovered topics after filtering:')
for t_name, t_val in uncovered_topics:
    has_proj, proj = has_project_evidence(t_name)
    print(f'  {t_name}: has_proj={has_proj}, proj={proj}, topic_type={t_val.get("topic_type")}')

db.close()