import sys
sys.path.insert(0, '.')
from app.services.adaptive_selection_service import adaptive_selection_service
from app.services.knowledge_state_service import knowledge_state_service
from app.services.rag.rag_pipeline import rag_pipeline
from app.models.resume import Resume
from app.models.interview import InterviewSession, InterviewQuestion, InterviewAnswer
from app.models.skill import Skill, ResumeSkill
from app.models.relationship import Relationship
from app.models.rag import ResumeChunk
from app.core.database import SessionLocal
from app.services.evaluation.scorecard import scorecard_aggregator
import uuid
import json

db = SessionLocal()

# Find or create a test resume (Sarang Raj's resume)
resume = db.query(Resume).filter(Resume.filename.like('%sarang%')).first()
if not resume:
    # Use the first available resume
    resume = db.query(Resume).first()

if not resume:
    print('No resume found')
    db.close()
    exit()

print(f'Using resume: {resume.id} ({resume.filename})')
print(f'Raw text preview: {resume.raw_text[:200]}...')

# Create a fresh session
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

print(f'\nCreated session: {session_id}')

# Get knowledge state
k_state = knowledge_state_service.get_or_initialize_knowledge_state(sess, db)
print(f'\nKnowledge state topics:')
for t_name, t_val in k_state.get('topics', {}).items():
    is_ass = t_val.get('is_assessable')
    topic_type = t_val.get('topic_type')
    coverage = t_val.get('coverage_status')
    has_proj = t_name in k_state.get('projects', {})
    print(f'  {t_name}: is_assessable={is_ass}, type={topic_type}, coverage={coverage}, has_proj={has_proj}')

print(f'\nProjects: {list(k_state.get("projects", {}).keys())}')

# Generate the full 6-question plan
questions = []
for i in range(6):
    print(f'\n{"="*60}')
    print(f'Generating Question {i+1}...')
    
    # Get next question target
    sel = adaptive_selection_service.determine_next_question_target(session_id, db)
    
    print(f'Selected: {sel.target_topic}')
    print(f'  Strategy: {sel.strategy}')
    print(f'  Target Entity: {sel.target_entity}')
    print(f'  Target Project: {sel.target_project}')
    print(f'  Category: {sel.category}')
    print(f'  Difficulty: {sel.difficulty}')
    print(f'  Rationale: {sel.rationale}')
    print(f'  Phase: {"Skills (Q1-3)" if i < 3 else "Projects (Q4-6)"}')
    
    # Generate the actual question
    if i < 3:
        # Skills phase
        current_project = None
        allowed_projects = []
    else:
        # Projects phase
        current_project = sel.target_project
        allowed_projects = [sel.target_project] if sel.target_project else []
    
    # Get evidence for this target
    from app.services.rag.retrievers import BM25LexicalRetriever
    from app.services.rag.reranker import reranker
    
    # Retrieve evidence
    query = f"{sel.target_entity or sel.target_topic} {sel.category}"
    query_terms = query.split()
    bm25_results = BM25LexicalRetriever.retrieve(str(resume.id), query_terms, db=db, top_k=10, project_filter=current_project)
    
    # Convert BM25 results to EvidenceItem format
    evidence_items = []
    for chunk, score in bm25_results[:3]:
        from app.schemas.rag import EvidenceItem
        evidence_items.append(EvidenceItem(
            evidence_id=chunk.chunk_id,
            text=chunk.chunk_text,
            section=chunk.section,
            project=chunk.project,
            source_type="chunk",
            score=score,
            provenance="bm25"
        ))
    
    print(f'  Evidence items: {len(evidence_items)}')
    for e in evidence_items:
        print(f'    - {e.evidence_id}: {e.section} project={e.project} score={e.score:.3f} text={e.text[:80]}...')
    
    # Generate question
    req = {
        "resume_id": str(resume.id),
        "category": sel.category,
        "difficulty": sel.difficulty,
        "target_entity": sel.target_entity,
        "target_project": current_project,
        "count": 1,
    }
    from app.schemas.rag import QuestionGenerationRequest
    qg_req = QuestionGenerationRequest(**req)
    result = rag_pipeline.generate_grounded_question(str(resume.id), qg_req, db)
    
    if result and hasattr(result, 'question_text'):
        q_text = result.question_text
        evidence_ids = result.evidence_ids if hasattr(result, 'evidence_ids') else []
        evidence_text = result.evidence_text if hasattr(result, 'evidence_text') else ''
        print(f'  Generated: {q_text}')
        print(f'  Evidence IDs: {evidence_ids}')
        print(f'  Grounding Score: {result.grounding_score if hasattr(result, "grounding_score") else "N/A"}')
        
        questions.append({
            'position': i + 1,
            'phase': 'Skills' if i < 3 else 'Projects',
            'question': q_text,
            'category': sel.category,
            'difficulty': sel.difficulty,
            'target_entity': sel.target_entity,
            'target_project': current_project,
            'strategy': str(sel.strategy),
            'evidence_ids': evidence_ids,
            'evidence_text': evidence_text,
            'rationale': sel.rationale
        })
    else:
        print(f'  FAILED: {result}')
        questions.append({
            'position': i + 1,
            'phase': 'Skills' if i < 3 else 'Projects',
            'question': 'FAILED TO GENERATE',
            'category': sel.category,
            'difficulty': sel.difficulty,
            'target_entity': sel.target_entity,
            'target_project': current_project,
            'strategy': str(sel.strategy),
            'evidence_ids': [],
            'evidence_text': '',
            'rationale': sel.rationale
        })

# Print summary
print(f'\n{"="*60}')
print(f'FINAL 6-QUESTION INTERVIEW PLAN')
print(f'{"="*60}')

for q in questions:
    print(f'\nQ{q["position"]} [{q["phase"]}]:')
    print(f'  Question: {q["question"]}')
    print(f'  Category: {q["category"]}')
    print(f'  Difficulty: {q["difficulty"]}')
    print(f'  Target Entity: {q["target_entity"]}')
    print(f'  Target Project: {q["target_project"]}')
    print(f'  Strategy: {q["strategy"]}')
    if q["evidence_ids"]:
        print(f'  Evidence: {q["evidence_ids"]}')

# Verify no project references in Q1-Q3
print(f'\n{"="*60}')
print(f'VERIFICATION')
print(f'{"="*60}')

errors = []
for q in questions:
    if q['position'] <= 3:
        if q['target_project']:
            errors.append(f'Q{q["position"]}: Has target_project in Skills phase: {q["target_project"]}')
        # Check question text for project names
        q_lower = q['question'].lower()
        for proj_name in k_state.get('projects', {}).keys():
            if proj_name.lower() in q_lower:
                errors.append(f'Q{q["position"]}: Mentions project "{proj_name}" in Skills phase')

# Check Q4-Q6 have projects
for q in questions:
    if q['position'] >= 4:
        if not q['target_project']:
            errors.append(f'Q{q["position"]}: Missing target_project in Projects phase')

if errors:
    print('ERRORS:')
    for e in errors:
        print(f'  - {e}')
else:
    print('All checks passed!')
    print('  - Q1-Q3 are Skills phase (no project references)')
    print('  - Q4-Q6 are Projects phase (have project identifiers)')
    print('  - Phase separation enforced')

# Save to file
output = {
    'resume_id': str(resume.id),
    'session_id': str(session_id),
    'questions': questions
}
with open('interview_sample_6q.json', 'w') as f:
    json.dump(output, f, indent=2)
print(f'\nSaved to interview_sample_6q.json')

db.close()