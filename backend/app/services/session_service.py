import logging
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import List, Optional, Dict, Any, Set, Tuple
from uuid import UUID, uuid4
from threading import Lock
from fastapi import HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import exists, func, update

from app.models.resume import Resume
from app.models.project import Project
from app.models.interview import InterviewSession, InterviewQuestion, InterviewAnswer
from app.models.relationship import Relationship
from app.models.rag import ResumeClaim
from app.models.skill import Skill, ResumeSkill
from app.models.question_bank import QuestionBankQuestion
from app.schemas.session import (
    AskedQuestionState,
    KnowledgeGapItem,
    InterviewProgressState,
    InterviewStateResponse,
    SessionQuestionPlanItem,
    SessionResponse,
)
from app.services.evaluation.scorecard import scorecard_aggregator
from app.services.fallback_logging import check_session_skill_coverage
from app.services.adaptive_selection_service import adaptive_selection_engine
from app.services.user_skill_level_service import get_user_skill_level_service

logger = logging.getLogger(__name__)


def query_session_questions_ordered(db: Session, session_id: UUID) -> List[InterviewQuestion]:
    """Return a session's questions ordered strictly by slot_position.

    Legacy rows created without slot_position sort deterministically after slotted rows.
    """
    return (
        db.query(InterviewQuestion)
        .filter(InterviewQuestion.session_id == session_id)
        .order_by(
            InterviewQuestion.slot_position.asc().nulls_last(),
            InterviewQuestion.id.asc(),
        )
        .all()
    )


def resolve_slot_type(question: InterviewQuestion) -> str:
    """Normalize stored slot_type/question_type to 'skill' or 'project'."""
    raw = (question.slot_type or question.question_type or "").strip().lower()
    if raw == "project":
        return "project"
    return "skill"


def group_answers_by_question(answers: List[InterviewAnswer]) -> Dict[UUID, List[InterviewAnswer]]:
    grouped: Dict[UUID, List[InterviewAnswer]] = defaultdict(list)
    for answer in answers:
        grouped[answer.question_id].append(answer)
    return grouped


def load_project_identifier_map(db: Session, resume_id: UUID) -> Dict[str, str]:
    projects = db.query(Project).filter(Project.resume_id == resume_id).all()
    return {
        project.name: project.project_identifier
        for project in projects
        if project.name and project.project_identifier
    }


def build_asked_question_state(
    question: InterviewQuestion,
    question_answers: List[InterviewAnswer],
    project_id_map: Dict[str, str],
) -> AskedQuestionState:
    attempt_count = len(question_answers)
    answer_status = "UNANSWERED"
    latest_score = None
    latest_feedback = None

    if question_answers:
        sorted_answers = sorted(
            question_answers,
            key=lambda a: (
                getattr(a, "attempt_number", 0) or 0,
                a.created_at or datetime.min,
                str(a.id),
            ),
            reverse=True,
        )
        latest_answer = sorted_answers[0]
        answer_status = latest_answer.status
        latest_score = latest_answer.overall_score
        latest_feedback = latest_answer.evaluation_feedback

    slot_type = resolve_slot_type(question)
    topic = (question.target_entity or question.category) if slot_type == "skill" else None
    project_identifier = (
        project_id_map.get(question.target_project) if question.target_project else None
    )

    return AskedQuestionState(
        question_id=question.id,
        question_text=question.question_text,
        category=question.category,
        difficulty=question.difficulty,
        target_project=question.target_project,
        target_entity=question.target_entity,
        target_relationship=question.target_relationship,
        targeted_claim=question.targeted_claim,
        expected_concepts=list(question.expected_concepts or []),
        status=answer_status,
        attempt_count=attempt_count,
        latest_score=latest_score,
        latest_feedback_summary=latest_feedback,
        is_follow_up=bool(question.parent_question_id),
        parent_question_id=question.parent_question_id,
        asked_at=question.created_at,
        project_identifier=project_identifier,
        slot_position=question.slot_position,
        slot_type=slot_type,
        source=question.source,
        topic=topic,
    )


def compute_current_question_and_counts(
    session: InterviewSession,
    questions: List[InterviewQuestion],
    answers_by_question: Dict[UUID, List[InterviewAnswer]],
    project_id_map: Dict[str, str],
) -> Tuple[Optional[AskedQuestionState], int, int, int]:
    """Compute current question and answered counters from slot order and submitted answers."""
    answered_questions = 0
    skills_answered = 0
    projects_answered = 0
    current_question: Optional[AskedQuestionState] = None

    for question in questions:
        question_answers = answers_by_question.get(question.id, [])
        if question_answers:
            answered_questions += 1
            if resolve_slot_type(question) == "skill":
                skills_answered += 1
            else:
                projects_answered += 1
            continue

        if current_question is None and session.status == "IN_PROGRESS":
            current_question = build_asked_question_state(question, [], project_id_map)

    return current_question, answered_questions, skills_answered, projects_answered


# Track active executors for graceful shutdown
_active_executors: List[ThreadPoolExecutor] = []
_project_upgrade_pool: Optional[ThreadPoolExecutor] = None
_project_upgrade_lock = Lock()

# Project question taxonomy: 27 specific types grouped into 12 grounded families
PROJECT_FAMILY_DEFINITIONS: Dict[str, Dict[str, Any]] = {
    "architecture_design": {
        "label": "Architecture & Design",
        "types": ["architecture_based", "design_pattern", "technical_knowledge", "conceptual"],
        "requires_how_would_you": False,
        "guidance": "Ask how the main components work together, why a design pattern fits, or how a core concept works here.",
    },
    "tech_tradeoffs": {
        "label": "Technology Selection & Trade-offs",
        "types": ["technology_selection", "trade_off_and_comparison"],
        "requires_how_would_you": False,
        "min_techs": 2,
        "guidance": "Ask why one technology was chosen or what practical pros and cons come with using it here.",
    },
    "implementation_code": {
        "label": "Implementation & Code",
        "types": ["implementation_based", "code_explanation"],
        "requires_how_would_you": True,
        "guidance": "Since raw source code is not stored, ask how the student would structure or explain the logic cleanly using 'how would you...'.",
    },
    "database_storage": {
        "label": "Database & Storage",
        "types": ["database_related"],
        "requires_how_would_you": False,
        "category_gate": "DATABASE_CATEGORIES",
        "guidance": "Ask about table design, queries, indexing, or keeping stored data consistent in the project's database.",
    },
    "api_data_flow": {
        "label": "APIs, Data Flow & Integration",
        "types": ["api_related", "integration_based", "data_flow_and_processing"],
        "requires_how_would_you": False,
        "guidance": "Ask how data moves between frontend and backend or how APIs/services connect and validate inputs.",
    },
    "security_access": {
        "label": "Security & Access Control",
        "types": ["security_based"],
        "requires_how_would_you": False,
        "category_gate": "SECURITY_ELIGIBLE_CATEGORIES",
        "guidance": "Ask how user login, tokens, permissions, or input checks prevent common security mistakes.",
    },
    "performance_scaling": {
        "label": "Performance & Scalability",
        "types": ["performance_optimization", "scalability"],
        "requires_how_would_you": True,
        "guidance": "Ask what slows down first under heavy usage or how the student would speed up the slowest part.",
    },
    "reliability_debugging": {
        "label": "Reliability, Debugging & Problem Solving",
        "types": ["fault_tolerance", "debugging", "problem_solving", "scenario_based"],
        "requires_how_would_you": True,
        "guidance": "Give a clear failure or bug situation and ask step-by-step how the student would trace and fix it.",
    },
    "testing_deployment": {
        "label": "Testing & Deployment",
        "types": ["testing_related", "deployment_and_devops"],
        "requires_how_would_you": True,
        "guidance": "Ask how the student would test key flows reliably or handle deployment/container/build steps.",
    },
    "ai_ml_specific": {
        "label": "AI & ML Engineering",
        "types": ["ai_ml_specific"],
        "requires_how_would_you": False,
        "category_gate": "AI_ML_CATEGORIES",
        "guidance": "Ask specifically about prompts, models, accuracy, or output verification in the project's AI/ML layer.",
    },
    "product_evolution": {
        "label": "Real-World Use, Limits & Future Scope",
        "types": ["real_world_application", "feature_enhancement", "limitations_and_challenges", "future_scope"],
        "requires_how_would_you": True,
        "guidance": "Using 'how would you...', ask about a real-world edge case, current limitation, useful next feature, or future scope.",
    },
    "cross_project": {
        "label": "Cross-Project Integration",
        "types": ["cross_project_integration"],
        "requires_how_would_you": True,
        "min_projects": 2,
        "guidance": "Ask how the student would connect a component or idea from this project with another project on their resume.",
    },
}

PROJECT_ARCHETYPES: List[str] = list(PROJECT_FAMILY_DEFINITIONS.keys())

TYPE_TO_FAMILY: Dict[str, str] = {
    q_type: fam
    for fam, meta in PROJECT_FAMILY_DEFINITIONS.items()
    for q_type in meta["types"]
}

# Plain, neutral English baseline templates (target ~20 words, strictly <= 35 words).
PROJECT_TEMPLATES: Dict[str, List[str]] = {
    "architecture_design": [
        "In {project}, how did you split the main responsibilities around {tech} so changes stay clean?",
        "In {project}, what is the basic role of {tech} inside the project setup?",
        "In {project}, how would you organize the main modules so new features stay easy to add?",
    ],
    "tech_tradeoffs": [
        "In {project}, why choose {tech} over other tools, and what is one downside you noticed?",
        "In {project}, how do {tech} and {alt_tech} fit together, and what trade-off does that create?",
        "In {project}, what main limitation comes with using {tech} as the project grows?",
    ],
    "implementation_code": [
        "In {project}, how would you structure the core {tech} code to keep error handling clear?",
        "In {project}, how would you explain the main request logic in {tech} to a teammate?",
        "In {project}, how would you organize helper functions so repeated logic stays in one place?",
    ],
    "database_storage": [
        "In {project}, how would you design the {tech} tables or keys so lookups stay fast?",
        "In {project}, how would you handle two users updating the same {tech} record at once?",
        "In {project}, how would you organize your database schema as data grows?",
    ],
    "api_data_flow": [
        "In {project}, trace how data moves through {tech} from user input to the final response?",
        "In {project}, how would you handle bad input or missing fields in your {tech} flow?",
        "In {project}, how would you pass data cleanly between components without extra round trips?",
    ],
    "security_access": [
        "In {project}, what is the first security risk you would check around {tech}, and how would you fix it?",
        "In {project}, how would you verify that a user only accesses their own data?",
        "In {project}, how would you keep tokens, inputs, or secrets safe across requests?",
    ],
    "performance_scaling": [
        "In {project}, what part of {tech} would slow down first with 10x more users, and how would you speed it up?",
        "In {project}, how would you spot and fix the slowest step under heavy traffic?",
        "In {project}, what would you cache or optimize first if pages or responses started lagging?",
    ],
    "reliability_debugging": [
        "In {project}, if requests suddenly fail or hang in {tech}, how would you find the bug?",
        "In {project}, what happens if a key {tech} step fails mid-way, and how would you recover?",
        "In {project}, how would you track down an error that only happens occasionally?",
    ],
    "testing_deployment": [
        "In {project}, how would you test the {tech} logic cleanly before pushing updates live?",
        "In {project}, how would you automate checks or deployment steps using {tech} without slowing releases?",
        "In {project}, how would you decide what needs unit tests versus end-to-end checks?",
    ],
    "ai_ml_specific": [
        "In {project}, how do you check whether the {tech} output is accurate instead of wrong or made up?",
        "In {project}, what happens when {tech} returns unexpected results, and how would you handle it?",
        "In {project}, how would you measure and improve output quality over time?",
    ],
    "product_evolution": [
        "In {project}, how would you adapt {tech} for a real user problem outside a demo?",
        "In {project}, if you had two more weeks to upgrade {tech}, what feature or limit would you fix first?",
        "In {project}, what is the biggest current limitation, and how would you address it next?",
    ],
    "cross_project": [
        "If you connected {project} with {other_project}, how would they share data cleanly?",
        "How would you reuse the {tech} approach from {project} inside a system like {other_project}?",
        "If you merged one feature from {project} into another project, what integration challenge would appear first?",
    ],
}


def validate_project_question(
    text: str,
    project_name: str,
    existing_texts: Optional[List[str]] = None,
    max_words: Optional[int] = None,
    secondary_project: Optional[str] = None,
) -> Tuple[bool, str]:
    """Check project question structure, simplicity, hard 35-word cap, and exact dedupe."""
    from app.core.config import settings

    hard_max = max_words if max_words is not None else getattr(settings, "MAX_PROJECT_QUESTION_WORDS", 35)
    cleaned = (text or "").strip()
    if not cleaned:
        return False, "Question text is empty"
    if re.search(r"\{[a-zA-Z0-9_]+\}", cleaned):
        return False, "Unresolved template placeholder"
    if not project_name:
        return False, "Project name is empty"

    lower_text = cleaned.lower()
    base_name = re.split(r"\s+(?:[-–—]+)\s+|:\s+", project_name, maxsplit=1)[0].strip()
    matches_full = project_name.lower() in lower_text
    matches_base = len(base_name) >= 3 and base_name.lower() in lower_text
    if not matches_full and not matches_base:
        return False, f"Project name '{project_name}' missing from question"

    if re.search(r"[.!]{2,}|\.\?|!\?|\?\?", cleaned):
        return False, "Malformed punctuation"
    if cleaned.count("?") != 1 or not cleaned.endswith("?"):
        return False, "Must end with a single '?'"

    # Allow 1 or 2 short sentences max; reject dense multi-clause cramming
    sentence_parts = [s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if s.strip()]
    if len(sentence_parts) > 2:
        return False, f"Too many sentences ({len(sentence_parts)}, max 2)"
    clause_markers = len(re.findall(r"\b(?:while|whereas|furthermore|additionally|ensuring|maintaining)\b", lower_text))
    body_after_intro = re.sub(r"^in\s+[^,]+,\s*", "", lower_text)
    if clause_markers >= 2 or body_after_intro.count(",") >= 3:
        return False, "Too many stacked clauses; use simpler direct phrasing"

    word_count = len(cleaned.split())
    if word_count < 8:
        return False, f"Too short ({word_count} words)"
    if word_count > hard_max:
        return False, f"Too long ({word_count} words, max {hard_max})"

    if existing_texts:
        norm = re.sub(r"\s+", " ", lower_text).strip()
        for other in existing_texts:
            other_norm = re.sub(r"\s+", " ", (other or "").lower()).strip()
            if norm == other_norm:
                return False, "Duplicate question"

    return True, ""


def _select_eligible_template(
    archetype: str,
    project_name: str,
    technologies: List[str],
    secondary_project: Optional[str] = None,
) -> Tuple[str, Dict[str, str]]:
    """Pick the first template whose required fields are all stored and non-empty."""
    clean_techs = [t.strip() for t in technologies if isinstance(t, str) and t.strip()]
    available: Dict[str, str] = {"project": project_name.strip()}
    if len(clean_techs) >= 1:
        available["tech"] = clean_techs[0]
    if len(clean_techs) >= 2:
        available["alt_tech"] = clean_techs[1]
    if secondary_project and secondary_project.strip():
        available["other_project"] = secondary_project.strip()

    family = TYPE_TO_FAMILY.get(archetype, archetype)
    candidates = PROJECT_TEMPLATES.get(family) or PROJECT_TEMPLATES["architecture_design"]
    for template in candidates:
        placeholders = set(re.findall(r"\{(\w+)\}", template))
        if all(ph in available and available[ph] for ph in placeholders):
            return template, available

    minimal = f"In {project_name}, how does the main design keep things reliable and easy to update?"
    return minimal, {"project": project_name.strip()}


def _build_project_llm_prompt(
    project: Project,
    family: str,
    q_type: str,
    difficulty: int,
    focus_tech: Optional[str],
    avoid_texts: List[str],
    other_project_name: Optional[str] = None,
    retry_feedback: Optional[str] = None,
) -> Tuple[str, str]:
    """Build plain, neutral English prompts tailored for college students."""
    from app.core.config import settings

    target_words = getattr(settings, "TARGET_PROJECT_QUESTION_WORDS", 25)
    max_words = getattr(settings, "MAX_PROJECT_QUESTION_WORDS", 35)
    fam_meta = PROJECT_FAMILY_DEFINITIONS.get(family, PROJECT_FAMILY_DEFINITIONS["architecture_design"])

    tech_list = [t for t in (project.technologies or []) if isinstance(t, str) and t.strip()]
    evidence_lines = [e for e in (project.evidence_texts or []) if isinstance(e, str) and e.strip()][:5]
    facts_block = "\n".join(f"- {line}" for line in evidence_lines) or "- (no bullet details stored)"
    tech_text = ", ".join(tech_list) if tech_list else "(none listed)"

    level_note = (
        "Ask a clear conceptual 'why/what' question about how it works (Level 1)."
        if difficulty <= 1
        else f"Difficulty Level {difficulty} of 4 (practical engineering depth, plain wording)."
    )
    hypothetical_note = (
        "Ask 'how would you...' since code snippets or future changes are not stored."
        if fam_meta.get("requires_how_would_you")
        else "If a detail is not in the stored facts, ask 'how would you...'."
    )

    system_instruction = (
        "You are a friendly technical interviewer talking to an Indian college student.\n"
        "Output ONLY valid JSON with keys \"question_text\" (string) and \"expected_concepts\" (array of 2-4 short strings).\n"
        "Strict language and grounding rules:\n"
        f"- Write in plain, neutral English. Target ~{target_words} words, hard max {max_words} words.\n"
        "- Use 1 or 2 short sentences ending with a single '?'. Never stack multiple clauses with 'while ensuring/maintaining...'.\n"
        "- Avoid heavy buzzwords ('architect', 'orchestrate', 'mitigate', 'leverage', 'paradigm'). Use plain words ('handle', 'keep', 'fix', 'connect', 'choose').\n"
        "- Include the exact project name. Use ONLY stored facts/technologies; never invent metrics or unstored features.\n"
        f"- {hypothetical_note}"
    )

    type_label = q_type.replace("_", " ")
    prompt = (
        f"Project name: {project.name}\n"
        f"Stored technologies: {tech_text}\n"
        f"Primary focus technology: {focus_tech or (tech_list[0] if tech_list else 'core design')}\n"
        f"Stored facts:\n{facts_block}\n"
        f"Question family: {fam_meta['label']} | Specific type: {type_label}\n"
        f"Type goal: {fam_meta['guidance']}\n"
        f"{level_note}\n"
    )
    if other_project_name and family == "cross_project":
        prompt += f"Second resume project for integration: {other_project_name}\n"
    if avoid_texts:
        prompt += "Avoid repeating or closely rephrasing these questions:\n" + "\n".join(f"- {t}" for t in avoid_texts) + "\n"
    if retry_feedback:
        prompt += f"FIX REQUIRED ON RETRY: {retry_feedback}\n"

    return system_instruction, prompt


def get_project_upgrade_pool() -> ThreadPoolExecutor:
    """Return the shared bounded pool for background LLM project-question upgrades."""
    global _project_upgrade_pool
    with _project_upgrade_lock:
        if _project_upgrade_pool is None:
            from app.core.config import settings
            workers = max(1, getattr(settings, "BACKGROUND_GENERATION_MAX_WORKERS", 3))
            _project_upgrade_pool = ThreadPoolExecutor(
                max_workers=workers,
                thread_name_prefix="bg-proj-upgrade",
            )
        return _project_upgrade_pool


def upgrade_project_slot_with_llm(
    session_id: UUID,
    question_id: UUID,
    expected_version: int,
    archetype: Optional[str] = None,
    db_factory: Optional[Any] = None,
    provider_override: Optional[Any] = None,
) -> Dict[str, Any]:
    """Generate a plain-English, grounded, non-repeating LLM project question and CAS-swap it in.

    Passes current-session questions plus up to 10 past questions for that user & project,
    enforces the 35-word limit and embedding similarity uniqueness with up to 2 retries,
    and preserves the baseline question intact on failure.
    """
    from app.core.config import settings
    from app.core.database import SessionLocal
    from app.services.llm.factory import get_llm_provider
    from app.services.rag.embedding_service import embedding_service
    from app.services.rag.validator import grounding_validator

    session_factory = db_factory or SessionLocal
    db = session_factory()
    try:
        slot = db.query(InterviewQuestion).filter(InterviewQuestion.id == question_id).first()
        if slot is None:
            return {"upgraded": False, "reason": "slot_not_found"}
        if slot.served_at is not None or slot.version != expected_version:
            return {"upgraded": False, "reason": "slot_already_changed_or_served"}

        already_answered = db.query(InterviewAnswer.id).filter(
            InterviewAnswer.question_id == question_id
        ).first()
        if already_answered is not None:
            return {"upgraded": False, "reason": "slot_already_answered"}

        session_row = db.query(InterviewSession).filter(InterviewSession.id == session_id).first()
        user_id = session_row.user_id if session_row else None

        project = None
        if slot.target_project:
            project = (
                db.query(Project)
                .filter(
                    Project.resume_id == slot.resume_id,
                    Project.name == slot.target_project,
                )
                .first()
            )
        if project is None:
            return {"upgraded": False, "reason": "project_not_found"}

        family = slot.question_family or (TYPE_TO_FAMILY.get(archetype or "", archetype) or "architecture_design")
        q_type = slot.project_question_type or (PROJECT_FAMILY_DEFINITIONS.get(family, {}).get("types", ["architecture_based"])[0])

        current_session_qs = (
            db.query(InterviewQuestion)
            .filter(
                InterviewQuestion.session_id == session_id,
                InterviewQuestion.id != question_id,
            )
            .all()
        )
        history_limit = getattr(settings, "PROJECT_HISTORY_PROMPT_LIMIT", 10)
        past_project_qs_query = (
            db.query(InterviewQuestion)
            .join(InterviewSession, InterviewQuestion.session_id == InterviewSession.id)
            .filter(
                InterviewQuestion.session_id != session_id,
                InterviewQuestion.target_project == project.name,
                InterviewQuestion.question_type == "project",
            )
        )
        if user_id is not None:
            past_project_qs_query = past_project_qs_query.filter(InterviewSession.user_id == user_id)
        else:
            past_project_qs_query = past_project_qs_query.filter(InterviewQuestion.resume_id == slot.resume_id)

        past_project_qs = (
            past_project_qs_query
            .order_by(InterviewQuestion.created_at.desc())
            .limit(history_limit)
            .all()
        )

        # Prompt gets current session + last 10 for this project; validator embeds all fetched history
        comparison_qs = list(current_session_qs) + list(past_project_qs)
        avoid_texts: List[str] = []
        seen_norm: Set[str] = set()
        for q_obj in comparison_qs:
            t = (getattr(q_obj, "question_text", None) or "").strip()
            t_norm = re.sub(r"\s+", " ", t.lower())
            if t and t_norm not in seen_norm:
                seen_norm.add(t_norm)
                avoid_texts.append(t)

        other_proj_name = None
        if family == "cross_project":
            other_row = (
                db.query(Project.name)
                .filter(Project.resume_id == slot.resume_id, Project.name != project.name)
                .order_by(Project.project_identifier.asc())
                .first()
            )
            other_proj_name = other_row[0] if other_row else None

        provider = provider_override or get_llm_provider(role="generation")
        max_retries = getattr(settings, "PROJECT_UPGRADE_MAX_RETRIES", 2)
        dup_threshold = getattr(settings, "PROJECT_DUPLICATE_SIMILARITY_THRESHOLD", 0.80)
        max_words = getattr(settings, "MAX_PROJECT_QUESTION_WORDS", 35)

        candidate_text = ""
        payload: Dict[str, Any] = {}
        retry_feedback: Optional[str] = None
        last_reason = "generation_failed"
        rejected_texts: List[str] = []

        for attempt in range(max_retries + 1):
            system_instruction, prompt = _build_project_llm_prompt(
                project=project,
                family=family,
                q_type=q_type,
                difficulty=slot.difficulty,
                focus_tech=slot.target_entity,
                avoid_texts=avoid_texts[: history_limit + 6] + rejected_texts,
                other_project_name=other_proj_name,
                retry_feedback=retry_feedback,
            )
            gen_result = provider.generate_structured(
                prompt=prompt,
                system_instruction=system_instruction,
                temperature=0.25 if attempt == 0 else 0.4,
                timeout=getattr(settings, "LLM_REQUEST_TIMEOUT", 20.0),
            )
            payload = gen_result.parsed_json or {}
            candidate_text = str(payload.get("question_text") or payload.get("question") or "").strip()

            is_valid, invalid_reason = validate_project_question(
                text=candidate_text,
                project_name=project.name,
                existing_texts=avoid_texts,
                max_words=max_words,
                secondary_project=other_proj_name,
            )
            if not is_valid:
                last_reason = invalid_reason
                retry_feedback = f"Previous output failed ({invalid_reason}). Keep <= {max_words} simple words ending with '?'."
                if candidate_text:
                    rejected_texts.append(candidate_text)
                continue

            dup_res = grounding_validator.check_semantic_duplicate(
                new_question_text=candidate_text,
                existing_questions=comparison_qs,
                similarity_threshold=dup_threshold,
                extra_excluded_texts=rejected_texts,
                return_details=True,
                db=None,
            )
            if dup_res[0]:
                last_reason = str(dup_res[1])
                retry_feedback = f"Too similar to a past question ({last_reason}). Ask about a completely different aspect."
                rejected_texts.append(candidate_text)
                continue

            break
        else:
            db.execute(
                update(InterviewQuestion)
                .where(
                    InterviewQuestion.id == question_id,
                    InterviewQuestion.served_at.is_(None),
                    InterviewQuestion.version == expected_version,
                )
                .values(generation_error=f"LLM rejected after {max_retries + 1} attempts: {last_reason}"[:500])
            )
            db.commit()
            return {"upgraded": False, "reason": last_reason}

        q_emb = None
        try:
            q_emb = embedding_service.embed_query(candidate_text)
        except Exception as emb_err:
            logger.debug(f"Could not embed upgraded project question: {emb_err}")

        raw_concepts = payload.get("expected_concepts")
        updated_concepts = (
            [str(c).strip() for c in raw_concepts if str(c).strip()][:5]
            if isinstance(raw_concepts, list) and raw_concepts
            else list(slot.expected_concepts or [])
        )

        has_answer = exists().where(InterviewAnswer.question_id == InterviewQuestion.id)
        values_dict: Dict[str, Any] = {
            "question_text": candidate_text,
            "source": "llm",
            "version": expected_version + 1,
            "expected_concepts": updated_concepts,
            "generation_error": None,
        }
        if q_emb is not None:
            values_dict["embedding"] = q_emb
            values_dict["embedding_model"] = embedding_service.model_name

        updated = db.execute(
            update(InterviewQuestion)
            .where(
                InterviewQuestion.id == question_id,
                InterviewQuestion.served_at.is_(None),
                InterviewQuestion.version == expected_version,
                ~has_answer,
            )
            .values(**values_dict)
        )
        db.commit()
        if updated.rowcount == 0:
            return {"upgraded": False, "reason": "cas_conflict"}
        return {"upgraded": True, "family": family, "project_question_type": q_type, "question_text": candidate_text}
    except Exception as exc:
        db.rollback()
        err_msg = str(exc)[:500]
        logger.warning(f"Project slot {question_id} LLM upgrade failed (keeping baseline): {err_msg}")
        try:
            db.execute(
                update(InterviewQuestion)
                .where(
                    InterviewQuestion.id == question_id,
                    InterviewQuestion.served_at.is_(None),
                    InterviewQuestion.version == expected_version,
                )
                .values(generation_error=err_msg)
            )
            db.commit()
        except Exception as log_exc:
            logger.warning(f"Could not persist generation_error for slot {question_id}: {log_exc}")
        return {"upgraded": False, "reason": err_msg}
    finally:
        db.close()


def register_executor(executor: ThreadPoolExecutor):
    """Register an executor for graceful shutdown tracking."""
    _active_executors.append(executor)


def shutdown_session_service_pools():
    """Gracefully shutdown all tracked executors."""
    global _active_executors, _project_upgrade_pool
    logger.info(f"Shutting down {len(_active_executors)} session service executors...")
    for executor in _active_executors:
        try:
            executor.shutdown(wait=True)
        except Exception as e:
            logger.warning(f"Executor shutdown warning: {e}")
    _active_executors.clear()
    with _project_upgrade_lock:
        if _project_upgrade_pool is not None:
            _project_upgrade_pool.shutdown(wait=True)
            _project_upgrade_pool = None


def mark_abandoned_sessions(db: Session) -> int:
    """
    Background job to mark IN_PROGRESS sessions as ABANDONED if they have been
    inactive for longer than the configured threshold.
    
    Returns the number of sessions marked as abandoned.
    """
    from app.core.config import settings
    from datetime import timedelta
    
    cutoff_time = datetime.now(timezone.utc) - timedelta(hours=settings.SESSION_ABANDONMENT_HOURS)
    
    # Find IN_PROGRESS sessions that started before the cutoff time
    # (sessions that have been in progress for longer than the abandonment threshold)
    abandoned_sessions = db.query(InterviewSession).filter(
        InterviewSession.status == "IN_PROGRESS",
        InterviewSession.started_at < cutoff_time
    ).all()
    
    count = 0
    for session in abandoned_sessions:
        session.status = "ABANDONED"
        session.completed_at = datetime.now(timezone.utc)
        
        # Update session_state
        state = dict(session.session_state or {})
        state["end_reason"] = "ABANDONED"
        state["abandoned_at"] = datetime.now(timezone.utc).isoformat()
        session.session_state = state
        
        count += 1
        logger.info(f"Marked session {session.id} as ABANDONED (started at {session.started_at})")
    
    if count > 0:
        db.commit()
        logger.info(f"Marked {count} sessions as ABANDONED")
    
    return count


def schedule_abandonment_check():
    """
    Schedule the abandonment check to run periodically.
    This should be called from a background scheduler (e.g., APScheduler).
    Exceptions are logged and never kill the periodic task.
    """
    from app.core.database import SessionLocal
    db = SessionLocal()
    try:
        count = mark_abandoned_sessions(db)
        return count
    except Exception as e:
        logger.error(f"Abandonment check failed: {e}", exc_info=True)
        return 0
    finally:
        db.close()


class InterviewSessionService:
    """
    Manages the production lifecycle of interview sessions, question associations,
    session state tracking, difficulty progression, and state persistence.
    """

    def create_session(
        self,
        resume_id: UUID,
        db: Session,
        initial_difficulty: int = 3,
        session_metadata: Optional[Dict[str, Any]] = None,
        user_id: Optional[UUID] = None,
        generate_question_plan: bool = True
    ) -> InterviewSession:
        """
        Creates a new interview session for an existing candidate resume.
        Uses user's skill levels for Q1-3 difficulty ramp and overall level for Q4-6.
        """
        resume = db.query(Resume).filter(Resume.id == resume_id).first()
        if not resume:
            raise HTTPException(status_code=404, detail="Resume record not found.")

        # Ensure session cannot be started with another user's resume
        if resume.user_id is not None:
            if user_id is not None and resume.user_id != user_id:
                raise HTTPException(
                    status_code=403,
                    detail="Forbidden: Cannot start interview with another user's resume."
                )
            if user_id is None:
                raise HTTPException(
                    status_code=401,
                    detail="Authentication required to start interview with this resume."
                )

        resolved_user_id = user_id or resume.user_id

        # Get user's skill levels for this resume's skills
        from app.core.config import settings
        min_q_lvl = getattr(settings, "MIN_QUESTION_LEVEL", 1)
        max_q_lvl = getattr(settings, "MAX_QUESTION_LEVEL", 4)
        if resolved_user_id:
            skill_service = get_user_skill_level_service(db)
            levels = skill_service.get_session_start_levels(resolved_user_id, resume_id)
            
            # Use overall level for initial_difficulty if not explicitly provided
            if initial_difficulty == 3:  # Default value, use user's level
                initial_difficulty = levels["overall_level"]
            
            # Store skill levels in session state for question selection
            skill_levels = levels["skill_levels"]
        else:
            skill_levels = {}
        
        if initial_difficulty < 1 or initial_difficulty > 5:
            raise HTTPException(status_code=400, detail="initial_difficulty must be between 1 and 5.")
        initial_difficulty = max(min_q_lvl, min(max_q_lvl, initial_difficulty))

        now_utc = datetime.now(timezone.utc)
        initial_state = {
            "tested_skills": [],
            "tested_technologies": [],
            "tested_relationships": [],
            "tested_claims": [],
            "tested_projects": [],
            "knowledge_gaps": [],
            "metadata": session_metadata or {},
            "user_skill_levels": skill_levels,
        }

        session = InterviewSession(
            id=uuid4(),
            user_id=resolved_user_id,
            resume_id=resume_id,
            status="IN_PROGRESS",
            current_difficulty=initial_difficulty,
            completed_questions=0,
            total_questions=0,
            category_scores={},
            session_state=initial_state,
            started_at=now_utc,
            completed_at=None,
        )
        db.add(session)
        db.flush()

        try:
            from app.services.knowledge_state_service import knowledge_state_service
            from sqlalchemy.orm.attributes import flag_modified
            k_state = knowledge_state_service.initialize_knowledge_state(session, db)
            initial_state["knowledge_state"] = k_state
            session.session_state = initial_state
            flag_modified(session, "session_state")
        except Exception as e:
            logger.warning(f"Failed to pre-initialize knowledge state for session {session.id}: {e}")

        # Generate and store the fixed 6-question plan
        if generate_question_plan:
            try:
                question_plan = self._generate_question_plan(resume_id, db, initial_difficulty, resolved_user_id, skill_levels)
                # Store in session_state for retrieval
                session_state = dict(session.session_state or {})
                session_state["question_plan"] = [item.model_dump(mode="json") for item in question_plan]
                session.session_state = session_state
                flag_modified(session, "session_state")
                # Also store total_questions as 6
                session.total_questions = 6
                
                # Create InterviewQuestion records for all 6 slots
                self._create_questions_from_plan(session, question_plan, db)
                # Commit before dispatching background upgrades so workers can read the rows
                db.commit()
                db.refresh(session)
            except Exception as e:
                import traceback
                logger.warning(f"Failed to generate question plan for session {session.id}: {e}\n{traceback.format_exc()}")
                db.rollback()
                raise  # Re-raise so the session is not committed
        else:
            session.total_questions = 0
            db.commit()
            db.refresh(session)

        # Dispatch bounded background LLM upgrades for project slots Q4-Q6 using CAS
        if generate_question_plan:
            try:
                project_slots = (
                    db.query(InterviewQuestion)
                    .filter(
                        InterviewQuestion.session_id == session.id,
                        InterviewQuestion.slot_position.in_([4, 5, 6]),
                        InterviewQuestion.question_type == "project",
                    )
                    .order_by(InterviewQuestion.slot_position.asc())
                    .all()
                )
                pool = get_project_upgrade_pool()
                for slot in project_slots:
                    family = slot.question_family or "architecture_design"
                    pool.submit(
                        upgrade_project_slot_with_llm,
                        session.id,
                        slot.id,
                        slot.version,
                        family,
                    )
                    logger.info(
                        f"Dispatched CAS LLM upgrade for Q{slot.slot_position} "
                        f"(family={family}, type={slot.project_question_type}, session={session.id})"
                    )
            except Exception as e:
                logger.warning(f"Failed to dispatch background project question upgrade: {e}")

        logger.info(f"Created interview session {session.id} for resume {resume_id} (difficulty={initial_difficulty})")
        
        # T6: Fallback Logging - Check skill coverage and log skills with <3 questions
        try:
            check_session_skill_coverage(str(session.id), db, min_questions=3)
        except Exception as e:
            logger.warning(f"Fallback logging check failed for session {session.id}: {e}")
        
        return session

    def _generate_question_plan(
        self,
        resume_id: UUID,
        db: Session,
        initial_difficulty: int = 3,
        user_id: Optional[UUID] = None,
        skill_levels: Optional[Dict[str, int]] = None
    ) -> List[SessionQuestionPlanItem]:
        """
        Generates a fixed 6-question plan for the interview session:
        - Q1-Q3: Skills-based questions (from Question Bank, Option C ramp + tight band)
        - Q4-Q6: Project-based questions (from Projects section, clipped to MAX_QUESTION_LEVEL)

        Skill selection orders candidate skills by resume prominence, then least recently tested
        by this user, with a deterministic lowercase-key tie-break. Never database order.
        """
        import statistics
        from app.core.canonicalizer import normalize_skill_key, resolve_skill_record
        from app.core.config import settings
        from app.services.user_skill_level_service import get_user_skill_level_service

        min_level = getattr(settings, "MIN_QUESTION_LEVEL", 1)
        max_level = getattr(settings, "MAX_QUESTION_LEVEL", 4)
        max_shift = getattr(settings, "SKILL_SLOT_MAX_SHIFT", 1)
        default_level = getattr(settings, "DEFAULT_USER_LEVEL", 2)
        ramp_offsets = list(getattr(settings, "SKILL_SLOT_RAMP_OFFSETS", [-1, 0, 1]))
        if not ramp_offsets:
            ramp_offsets = [-1, 0, 1]

        plan: List[SessionQuestionPlanItem] = []

        # 1. Load projects first so skill prominence can use project technologies and evidence
        projects = db.query(Project).filter(Project.resume_id == resume_id).order_by(Project.project_identifier).all()

        # 2. Load resume skills and compute prominence + least-recently-tested order
        ordered_skills = self._order_candidate_skills(
            db=db,
            resume_id=resume_id,
            projects=projects,
            user_id=user_id,
            max_level=max_level,
        )

        # Fallback to most common active skills in DB if resume has zero bank-covered skills
        if not ordered_skills:
            top_skills = db.query(
                Skill.canonical_name,
                func.count(QuestionBankQuestion.id).label("count"),
            ).join(
                QuestionBankQuestion, QuestionBankQuestion.skill_id == Skill.id
            ).filter(
                QuestionBankQuestion.is_active == True,
                QuestionBankQuestion.difficulty_level <= max_level,
            ).group_by(
                Skill.canonical_name
            ).order_by(
                func.count(QuestionBankQuestion.id).desc(),
                func.lower(Skill.canonical_name).asc(),
            ).limit(5).all()

            ordered_skills = [row[0] for row in top_skills]
            logger.warning(
                f"No bank-covered skills found for resume {resume_id}; using top DB bank skills: {ordered_skills}"
            )

        if not ordered_skills:
            raise ValueError("Question bank has no active questions available for skill slots.")

        # 3. Resolve overall level and per-skill levels (normalized keys, D7)
        overall_level = max(min_level, min(max_level, initial_difficulty))
        if user_id:
            stored_overall = get_user_skill_level_service(db).get_user_overall_level(user_id)
            if stored_overall is not None:
                overall_level = max(min_level, min(max_level, stored_overall))

        normalized_skill_levels: Dict[str, int] = {}
        for k, v in (skill_levels or {}).items():
            normalized_skill_levels[normalize_skill_key(k)] = v

        # Provisional band from top candidate skills, then pre-check Tier-1 before Tier-2
        chosen_skills = self._choose_rotation_skills_for_session(
            db=db,
            ordered_skills=ordered_skills,
            normalized_skill_levels=normalized_skill_levels,
            overall_level=overall_level,
            user_id=user_id,
            min_level=min_level,
            max_level=max_level,
            max_shift=max_shift,
            default_level=default_level,
        )
        unique_chosen = list(dict.fromkeys(chosen_skills))
        chosen_levels = [
            max(
                min_level,
                min(
                    max_level,
                    normalized_skill_levels.get(normalize_skill_key(name), default_level),
                ),
            )
            for name in unique_chosen
        ]

        # Option C tight band: ONE session base (median of >=3 chosen skills, else overall_level)
        if len(unique_chosen) >= 3:
            session_base = int(statistics.median(chosen_levels))
        else:
            session_base = overall_level
        session_base = max(min_level, min(max_level, session_base))

        band_low = max(min_level, session_base - max_shift)
        band_high = min(max_level, session_base + max_shift)

        logger.info(
            f"Option C difficulty band: base={session_base}, band=[{band_low}, {band_high}], "
            f"max_level={max_level}, chosen_skills={unique_chosen}, skill_levels={chosen_levels}"
        )

        # 4. Select Q1-Q3 inside the tight band with soft cross-session exclusion
        skills_question_count = 0
        selected_questions = []

        for idx in range(3):
            position = idx + 1
            target_skill = chosen_skills[idx]
            skill_lvl = max(
                min_level,
                min(
                    max_level,
                    normalized_skill_levels.get(normalize_skill_key(target_skill), session_base),
                ),
            )
            ramp_offset = ramp_offsets[idx % len(ramp_offsets)]
            skill_delta = max(-max_shift, min(max_shift, skill_lvl - session_base))
            target_difficulty = max(band_low, min(band_high, session_base + ramp_offset + skill_delta))

            question = self._select_question_for_skill_slot(
                db=db,
                target_skill=target_skill,
                target_difficulty=target_difficulty,
                selected_questions=selected_questions,
                candidate_id=user_id,
                candidate_skills=ordered_skills,
                band_low=band_low,
                band_high=band_high,
                max_level=max_level,
            )

            if question:
                selected_questions.append(question)
                served_diff = min(max_level, question.difficulty_level)
                plan.append(SessionQuestionPlanItem(
                    position=position,
                    question_type="skills",
                    target_entity=question.skill,
                    category=question.topic,
                    difficulty=served_diff,
                    source="bank",
                    source_question_id=question.id,
                ))
                skills_question_count += 1
            else:
                logger.error(
                    f"Question bank missing questions for slot {position} "
                    f"(skill={target_skill}, requested={target_difficulty}, band=[{band_low}, {band_high}])"
                )

        if skills_question_count < 3:
            logger.error(
                f"Question bank insufficient for 3 skill questions (got {skills_question_count}/3). "
                f"Skills ordered: {ordered_skills}"
            )
            while skills_question_count < 3:
                skills_question_count += 1
                position = skills_question_count
                target_skill = chosen_skills[position - 1]
                ramp_offset = ramp_offsets[(position - 1) % len(ramp_offsets)]
                difficulty = max(band_low, min(band_high, session_base + ramp_offset))
                plan.append(SessionQuestionPlanItem(
                    position=position,
                    question_type="skills",
                    target_entity=target_skill,
                    category="Fundamentals",
                    difficulty=difficulty
                ))

        # 5. Generate Q4-Q6: LRU rotation across ALL projects and eligible families
        if projects:
            proj_last_asked, fam_last_asked, type_last_asked, entity_last_asked = self._get_project_rotation_history(
                db=db,
                resume_id=resume_id,
                user_id=user_id,
            )
            epoch = datetime.min.replace(tzinfo=timezone.utc)
            ordered_projects = sorted(
                projects,
                key=lambda p: (
                    p.name.strip().lower() in proj_last_asked,
                    proj_last_asked.get(p.name.strip().lower(), (epoch, 0)),
                    p.project_identifier,
                ),
            )
            used_families_in_session: Set[str] = set()
            for slot_idx in range(3):
                position = 4 + slot_idx
                proj = ordered_projects[slot_idx % len(ordered_projects)]
                chosen_family, chosen_type, focus_tech, secondary_proj = self._select_project_slot_assignment(
                    db=db,
                    project=proj,
                    all_projects=projects,
                    difficulty=overall_level,
                    used_families=used_families_in_session,
                    family_last_asked=fam_last_asked,
                    type_last_asked=type_last_asked,
                    entity_last_asked=entity_last_asked,
                )
                used_families_in_session.add(chosen_family)
                fam_label = PROJECT_FAMILY_DEFINITIONS.get(chosen_family, {}).get("label", "Architecture & Design")
                plan.append(SessionQuestionPlanItem(
                    position=position,
                    question_type="project",
                    target_project=proj.name,
                    target_entity=focus_tech,
                    category=fam_label,
                    difficulty=overall_level,
                    project_question_type=chosen_type,
                    question_family=chosen_family,
                    secondary_project=secondary_proj,
                ))
        else:
            fallback_families = ["architecture_design", "implementation_code", "product_evolution"]
            for i in range(3):
                position = 4 + i
                fam = fallback_families[i % len(fallback_families)]
                q_type = PROJECT_FAMILY_DEFINITIONS[fam]["types"][0]
                plan.append(SessionQuestionPlanItem(
                    position=position,
                    question_type="project",
                    target_project="Candidate Experience",
                    target_entity=None,
                    category=PROJECT_FAMILY_DEFINITIONS[fam]["label"],
                    difficulty=overall_level,
                    project_question_type=q_type,
                    question_family=fam,
                ))
        
        return plan

    def _create_question_from_plan_item(
        self,
        session: InterviewSession,
        plan_item: SessionQuestionPlanItem,
        db: Session
    ):
        """
        Create a single InterviewQuestion record from a plan item.
        """
        from app.models.interview import InterviewQuestion
        from app.services.question_bank_service import get_question_bank_service
        from app.schemas.question_bank import QuestionBankSelectionRequest
        from datetime import datetime, timezone
        
        position = plan_item.position
        question_type = plan_item.question_type
        target_entity = plan_item.target_entity
        category = plan_item.category
        difficulty = plan_item.difficulty
        target_project = plan_item.target_project
        source = getattr(plan_item, 'source', None)
        source_question_id = getattr(plan_item, 'source_question_id', None)
        target_project = plan_item.target_project
        
        if question_type == "skills" and source_question_id:
            # Skill question from bank - fetch the question and create READY record
            question = db.query(QuestionBankQuestion).filter(
                QuestionBankQuestion.id == source_question_id
            ).first()
            
            if question:
                interview_q = InterviewQuestion(
                    id=uuid4(),
                    session_id=session.id,
                    resume_id=session.resume_id,
                    question_text=question.question,
                    difficulty=question.difficulty_level,
                    category=question.topic,
                    question_type="skills",
                    target_entity=question.skill,
                    slot_status="READY",
                    slot_position=position,
                    source="bank",
                    source_question_id=question.id,
                    slot_type="skills",
                    evidence_ids=question.expected_concepts or [],
                    expected_concepts=question.expected_concepts or [],
                    rationale="Selected from question bank",
                    created_at=datetime.now(timezone.utc),
                    version=1,
                )
                db.add(interview_q)
            else:
                logger.error(f"Question bank question not found: {source_question_id}")
        elif question_type == "project":
            q_family = getattr(plan_item, "question_family", None)
            p_q_type = getattr(plan_item, "project_question_type", None)
            secondary_proj = getattr(plan_item, "secondary_project", None)
            baseline_question = self._generate_baseline_project_question(
                target_project=target_project,
                target_entity=target_entity,
                category=category,
                difficulty=difficulty,
                position=position,
                db=db,
                resume_id=session.resume_id,
                question_family=q_family,
                project_question_type=p_q_type,
                secondary_project=secondary_proj,
            )
            interview_q = InterviewQuestion(
                id=uuid4(),
                session_id=session.id,
                resume_id=session.resume_id,
                question_text=baseline_question["question_text"],
                difficulty=difficulty,
                category=category,
                question_type="project",
                project_question_type=p_q_type,
                question_family=q_family,
                target_entity=target_entity,
                target_project=target_project,
                slot_status="READY",
                slot_position=position,
                source="baseline",
                source_question_id=None,
                slot_type="project",
                evidence_ids=baseline_question.get("evidence_ids", []),
                expected_concepts=baseline_question.get("expected_concepts", []),
                rationale=f"Baseline project question for {target_project}",
                created_at=datetime.now(timezone.utc),
                version=1,
            )
            db.add(interview_q)
        else:
            # Placeholder for skill question without bank question
            # Generate a basic question text to avoid empty questions
            fallback_text = f"Describe your experience with {target_entity} at a difficulty level {difficulty}. What challenges have you faced and how did you overcome them?"
            interview_q = InterviewQuestion(
                id=uuid4(),
                session_id=session.id,
                resume_id=session.resume_id,
                question_text=fallback_text,
                difficulty=difficulty,
                category=category,
                question_type=question_type,
                target_entity=target_entity,
                slot_status="PENDING",
                slot_position=position,
                source="bank",
                source_question_id=None,
                slot_type="skills",
                evidence_ids=[],
                expected_concepts=[target_entity] if target_entity else [],
                rationale="Fallback - question bank missing",
                created_at=datetime.now(timezone.utc),
                version=1,
            )
            db.add(interview_q)

    def _create_questions_from_plan(
        self,
        session: InterviewSession,
        question_plan: List[SessionQuestionPlanItem],
        db: Session
    ):
        """
        Create InterviewQuestion records for all 6 slots from the question plan.
        Q1-Q3 (skills): READY with question_text from bank
        Q4-Q6 (project): PENDING baseline, will be upgraded by background job
        """
        from app.models.interview import InterviewQuestion
        from app.services.question_bank_service import get_question_bank_service
        from app.schemas.question_bank import QuestionBankSelectionRequest
        from datetime import datetime, timezone
        
        for plan_item in question_plan:
            position = plan_item.position
            question_type = plan_item.question_type
            target_entity = plan_item.target_entity
            category = plan_item.category
            difficulty = plan_item.difficulty
            target_project = plan_item.target_project
            source = getattr(plan_item, 'source', None)
            source_question_id = getattr(plan_item, 'source_question_id', None)
            
            if question_type == "skills" and source_question_id:
                # Skill question from bank - fetch the question and create READY record
                question = db.query(QuestionBankQuestion).filter(
                    QuestionBankQuestion.id == source_question_id
                ).first()
                
                if question:
                    interview_q = InterviewQuestion(
                        id=uuid4(),
                        session_id=session.id,
                        resume_id=session.resume_id,
                        question_text=question.question,
                        difficulty=question.difficulty_level,
                        category=question.topic,
                        question_type="skills",
                        target_entity=question.skill,
                        slot_status="READY",
                        slot_position=position,
                        source="bank",
                        source_question_id=question.id,
                        slot_type="skills",
                        evidence_ids=question.expected_concepts or [],
                        expected_concepts=question.expected_concepts or [],
                        rationale="Selected from question bank",
                        created_at=datetime.now(timezone.utc),
                        version=1,
                    )
                    db.add(interview_q)
                else:
                    logger.error(f"Question bank question not found: {source_question_id}")
            elif question_type == "project":
                q_family = getattr(plan_item, "question_family", None)
                p_q_type = getattr(plan_item, "project_question_type", None)
                secondary_proj = getattr(plan_item, "secondary_project", None)
                baseline_question = self._generate_baseline_project_question(
                    target_project=target_project,
                    target_entity=target_entity,
                    category=category,
                    difficulty=difficulty,
                    position=position,
                    db=db,
                    resume_id=session.resume_id,
                    question_family=q_family,
                    project_question_type=p_q_type,
                    secondary_project=secondary_proj,
                )
                interview_q = InterviewQuestion(
                    id=uuid4(),
                    session_id=session.id,
                    resume_id=session.resume_id,
                    question_text=baseline_question["question_text"],
                    difficulty=difficulty,
                    category=category,
                    question_type="project",
                    project_question_type=p_q_type,
                    question_family=q_family,
                    target_entity=target_entity,
                    target_project=target_project,
                    slot_status="READY",
                    slot_position=position,
                    source="baseline",
                    source_question_id=None,
                    slot_type="project",
                    evidence_ids=baseline_question.get("evidence_ids", []),
                    expected_concepts=baseline_question.get("expected_concepts", []),
                    rationale=f"Baseline project question for {target_project}",
                    created_at=datetime.now(timezone.utc),
                    version=1,
                )
                db.add(interview_q)
            else:
                # Placeholder for skill question without bank question
                # Generate a basic question text to avoid empty questions
                fallback_text = f"Describe your experience with {target_entity} at a difficulty level {difficulty}. What challenges have you faced and how did you overcome them?"
                interview_q = InterviewQuestion(
                    id=uuid4(),
                    session_id=session.id,
                    resume_id=session.resume_id,
                    question_text=fallback_text,
                    difficulty=difficulty,
                    category=category,
                    question_type=question_type,
                    target_entity=target_entity,
                    slot_status="PENDING",
                    slot_position=position,
                    source="bank",
                    source_question_id=None,
                    slot_type="skills",
                    evidence_ids=[],
                    expected_concepts=[target_entity] if target_entity else [],
                    rationale="Fallback - question bank missing",
                    created_at=datetime.now(timezone.utc),
                    version=1,
                )
                db.add(interview_q)
        
        db.flush()
        
        # GUARD: Verify no PROJECT question has empty text - rollback if any does
        # (Skill questions may be PENDING with fallback text)
        all_questions = db.query(InterviewQuestion).filter(
            InterviewQuestion.session_id == session.id
        ).all()
        empty_questions = []
        for q in all_questions:
            if q.question_type == "project" and (not q.question_text or not q.question_text.strip()):
                empty_questions.append((q.slot_position, q.question_text))
        if empty_questions:
            logger.error(f"Session {session.id}: Project questions with empty text: {empty_questions}, rolling back")
            db.rollback()
            raise ValueError(f"Generated project questions have empty text: {empty_questions}")
        
        logger.info(f"Created {len(all_questions)} interview questions for session {session.id}")


    def _get_skill_tier_map(
        self,
        db: Session,
        skill_names: List[str],
    ) -> Dict[str, int]:
        """Resolve Skill.tier from DB / category metadata for each normalized key."""
        from app.core.canonicalizer import normalize_skill_key, resolve_skill_record, resolve_skill_tier

        tier_map: Dict[str, int] = {}
        for name in skill_names:
            key = normalize_skill_key(name)
            if key in tier_map:
                continue
            skill_row = resolve_skill_record(db, name)
            tier_map[key] = resolve_skill_tier(skill_row) if skill_row is not None else 1
        return tier_map

    def _skill_has_in_band_question(
        self,
        db: Session,
        skill_name: str,
        band_low: int,
        band_high: int,
        user_id: Optional[UUID],
        prefer_unused: bool = True,
    ) -> bool:
        """Check whether skill has an active bank question inside [band_low, band_high]."""
        from app.core.canonicalizer import normalize_skill_key
        from app.models.question_bank import CandidateQuestionHistory

        key = normalize_skill_key(skill_name)
        query = db.query(QuestionBankQuestion.id).filter(
            func.lower(QuestionBankQuestion.skill) == key,
            QuestionBankQuestion.is_active == True,
            QuestionBankQuestion.difficulty_level >= band_low,
            QuestionBankQuestion.difficulty_level <= band_high,
        )
        if not prefer_unused or user_id is None:
            return query.first() is not None

        seen_history_ids = {
            row[0]
            for row in db.query(CandidateQuestionHistory.question_bank_question_id)
            .filter(CandidateQuestionHistory.candidate_id == user_id)
            .all()
            if row[0] is not None
        }
        seen_session_ids = {
            row[0]
            for row in db.query(InterviewQuestion.source_question_id)
            .join(InterviewSession, InterviewQuestion.session_id == InterviewSession.id)
            .filter(
                InterviewSession.user_id == user_id,
                InterviewQuestion.source_question_id.isnot(None),
            )
            .all()
            if row[0] is not None
        }
        seen_ids = list(seen_history_ids | seen_session_ids)
        if seen_ids:
            query = query.filter(~QuestionBankQuestion.id.in_(seen_ids))
        return query.first() is not None

    def _choose_rotation_skills_for_session(
        self,
        db: Session,
        ordered_skills: List[str],
        normalized_skill_levels: Dict[str, int],
        overall_level: int,
        user_id: Optional[UUID],
        min_level: int,
        max_level: int,
        max_shift: int,
        default_level: int,
    ) -> List[str]:
        """Pick 3 distinct skills respecting tier priority and band eligibility."""
        import statistics
        from app.core.canonicalizer import normalize_skill_key

        if not ordered_skills:
            return []

        tier_map = self._get_skill_tier_map(db, ordered_skills)
        tier1 = [s for s in ordered_skills if tier_map.get(normalize_skill_key(s), 1) == 1]
        tier2 = [s for s in ordered_skills if tier_map.get(normalize_skill_key(s), 1) >= 2]

        seed_skills = (tier1 + tier2)[:3]
        seed_levels = [
            max(min_level, min(max_level, normalized_skill_levels.get(normalize_skill_key(s), default_level)))
            for s in seed_skills
        ]
        provisional_base = int(statistics.median(seed_levels)) if len(seed_skills) >= 3 else overall_level
        provisional_base = max(min_level, min(max_level, provisional_base))
        provisional_low = max(min_level, provisional_base - max_shift)
        provisional_high = min(max_level, provisional_base + max_shift)

        selected: List[str] = []
        selected_keys: Set[str] = set()

        def _add_if_new(skill_name: str) -> None:
            key = normalize_skill_key(skill_name)
            if key and key not in selected_keys and len(selected) < 3:
                selected.append(skill_name)
                selected_keys.add(key)

        # Pass 1: Tier-1 with unused question in band
        for sk in tier1:
            if len(selected) >= 3:
                break
            if self._skill_has_in_band_question(db, sk, provisional_low, provisional_high, user_id, prefer_unused=True):
                _add_if_new(sk)

        # Pass 2: Tier-1 with any active question in band (soft cross-session exclusion)
        for sk in tier1:
            if len(selected) >= 3:
                break
            if self._skill_has_in_band_question(db, sk, provisional_low, provisional_high, user_id, prefer_unused=False):
                _add_if_new(sk)

        # Pass 3: Tier-2 only when fewer than 3 Tier-1 skills qualify inside the band
        for prefer_unused in (True, False):
            for sk in tier2:
                if len(selected) >= 3:
                    break
                if self._skill_has_in_band_question(db, sk, provisional_low, provisional_high, user_id, prefer_unused=prefer_unused):
                    _add_if_new(sk)

        # Pass 4: D2 widening fallback (Tier-1 then Tier-2 outside band <= max_level)
        for sk in tier1 + tier2:
            if len(selected) >= 3:
                break
            _add_if_new(sk)

        # Last resort if bank literally has < 3 distinct skills
        while len(selected) < 3:
            selected.append(ordered_skills[len(selected) % len(ordered_skills)])

        return selected

    def _order_candidate_skills(
        self,
        db: Session,
        resume_id: UUID,
        projects: List[Project],
        user_id: Optional[UUID],
        max_level: int,
    ) -> List[str]:
        """Order resume skills by tier, unseen first, oldest last_tested, then prominence."""
        from app.core.canonicalizer import normalize_skill_key, resolve_skill_record, resolve_skill_tier

        resume_skills = (
            db.query(ResumeSkill, Skill)
            .join(Skill, ResumeSkill.skill_id == Skill.id)
            .filter(ResumeSkill.resume_id == resume_id)
            .all()
        )
        if not resume_skills:
            return []

        # Count how often each skill appears across stored project technologies and evidence
        project_mentions: Dict[int, float] = defaultdict(float)
        for proj in projects:
            seen_in_project: Set[int] = set()
            for raw_tech in (proj.technologies or []):
                if not isinstance(raw_tech, str) or not raw_tech.strip():
                    continue
                resolved = resolve_skill_record(db, raw_tech)
                if resolved is not None and resolved.id not in seen_in_project:
                    project_mentions[resolved.id] += 2.0
                    seen_in_project.add(resolved.id)
            evidence_blob = " ".join(proj.evidence_texts or []).lower()
            if evidence_blob:
                for _, skill in resume_skills:
                    key = normalize_skill_key(skill.canonical_name)
                    if key and re.search(rf"(?<!\w){re.escape(key)}(?!\w)", evidence_blob):
                        project_mentions[skill.id] += 1.0

        # Derive last_tested strictly from interview/answer history (never a separate mutable pointer)
        last_tested_by_skill: Dict[int, Tuple[datetime, int]] = {}
        if user_id is not None:
            past_rows = (
                db.query(
                    InterviewQuestion.target_entity,
                    InterviewQuestion.slot_type,
                    InterviewQuestion.question_type,
                    InterviewQuestion.slot_position,
                    func.coalesce(
                        InterviewAnswer.created_at,
                        InterviewQuestion.served_at,
                        InterviewQuestion.created_at,
                    ),
                )
                .join(InterviewSession, InterviewQuestion.session_id == InterviewSession.id)
                .outerjoin(InterviewAnswer, InterviewAnswer.question_id == InterviewQuestion.id)
                .filter(InterviewSession.user_id == user_id)
                .all()
            )
            for entity, slot_type, q_type, slot_pos, tested_at in past_rows:
                if slot_pos is not None and slot_pos > 3:
                    continue
                kind = (slot_type or q_type or "").strip().lower()
                if kind == "project" or not entity:
                    continue
                resolved = resolve_skill_record(db, entity)
                if resolved is None or tested_at is None:
                    continue
                stamp = tested_at if tested_at.tzinfo else tested_at.replace(tzinfo=timezone.utc)
                pos_rank = int(slot_pos or 0)
                prev = last_tested_by_skill.get(resolved.id)
                candidate_stamp = (stamp, pos_rank)
                if prev is None or candidate_stamp > prev:
                    last_tested_by_skill[resolved.id] = candidate_stamp

        # Keep only assessable skills that have active questions within max_level
        epoch = datetime.min.replace(tzinfo=timezone.utc)
        eligible: List[Tuple[int, bool, datetime, int, float, str, str]] = []
        for rs, skill in resume_skills:
            if (skill.category or "").strip() == "Concept":
                continue
            q_count = db.query(QuestionBankQuestion).filter(
                QuestionBankQuestion.skill_id == skill.id,
                QuestionBankQuestion.is_active == True,
                QuestionBankQuestion.difficulty_level <= max_level,
            ).count()
            if q_count == 0:
                logger.debug(f"Skipping skill {skill.canonical_name} - no active questions <= L{max_level}")
                continue
            skill_tier = resolve_skill_tier(skill)
            prominence = project_mentions.get(skill.id, 0.0) + float(rs.extraction_confidence or 0.0)
            tested_info = last_tested_by_skill.get(skill.id)
            last_tested_at = tested_info[0] if tested_info else epoch
            last_slot_pos = tested_info[1] if tested_info else 0
            eligible.append((
                skill_tier,
                tested_info is not None,
                last_tested_at,
                last_slot_pos,
                -prominence,
                normalize_skill_key(skill.canonical_name),
                skill.canonical_name,
            ))

        eligible.sort()
        return [item[6] for item in eligible]

    def _select_question_for_skill_slot(
        self,
        db: Session,
        target_skill: str,
        target_difficulty: int,
        selected_questions: List,
        candidate_id: Optional[UUID] = None,
        candidate_skills: Optional[List[str]] = None,
        band_low: Optional[int] = None,
        band_high: Optional[int] = None,
        max_level: Optional[int] = None,
    ):
        """Select a question respecting the Option C tight band and logging every fallback.

        Order:
        1. Exact (target_skill, target_difficulty)
        2. Nearest level of the same skill inside [band_low, band_high] (lower first)
        3. Another candidate skill inside [band_low, band_high] (exact level, then nearest)
        4. Most common active skills in bank inside [band_low, band_high]
        5. Last resort outside the band (still <= MAX_QUESTION_LEVEL)
        """
        from app.core.canonicalizer import normalize_skill_key
        from app.core.config import settings
        from app.services.question_bank_service import get_question_bank_service
        from app.schemas.question_bank import QuestionBankSelectionRequest

        min_lvl = getattr(settings, "MIN_QUESTION_LEVEL", 1)
        cap_lvl = getattr(settings, "MAX_QUESTION_LEVEL", 4) if max_level is None else max_level
        low_bound = min_lvl if band_low is None else max(min_lvl, band_low)
        high_bound = cap_lvl if band_high is None else min(cap_lvl, band_high)
        requested = max(low_bound, min(high_bound, target_difficulty))

        excluded_ids = [
            q if isinstance(q, UUID) else q.id
            for q in selected_questions
        ]
        # Never repeat a skill already picked for an earlier Q1-Q3 slot in this session
        used_skill_keys = {
            normalize_skill_key(getattr(q, "skill", None) or "")
            for q in selected_questions
            if not isinstance(q, UUID) and getattr(q, "skill", None)
        }
        qb_service = get_question_bank_service(db)

        def _try_pick(skill_name: str, level: int, allow_used_skill: bool = False):
            if not allow_used_skill and normalize_skill_key(skill_name) in used_skill_keys:
                return None
            if level < min_lvl or level > cap_lvl:
                return None
            result = qb_service.select_questions_for_candidate(
                QuestionBankSelectionRequest(
                    candidate_skills=[skill_name],
                    difficulties=[level],
                    count=1,
                    candidate_id=candidate_id,
                    exclude_question_ids=excluded_ids,
                    fallback_to_adjacent_levels=False,
                )
            )
            if result.slots and result.slots[0].question:
                return result.slots[0].question
            return None

        def _nearest_levels(center: int, lo: int, hi: int) -> List[int]:
            candidates = [lvl for lvl in range(lo, hi + 1) if lvl != center]
            candidates.sort(key=lambda lvl: (abs(lvl - center), lvl))
            return candidates

        # 1. Exact match
        q = _try_pick(target_skill, requested)
        if q:
            logger.info(
                f"Selected exact match: skill={target_skill}, requested_diff={requested}, "
                f"served_diff={q.difficulty_level}, band=[{low_bound}, {high_bound}]"
            )
            return q

        # 2. Nearest level of SAME skill inside the band (lower first)
        for adj_diff in _nearest_levels(requested, low_bound, high_bound):
            q = _try_pick(target_skill, adj_diff)
            if q:
                logger.warning(
                    f"Fallback (same_skill_in_band): skill={target_skill}, requested_diff={requested}, "
                    f"served_diff={q.difficulty_level}, band=[{low_bound}, {high_bound}]"
                )
                return q

        # 3. Another candidate skill inside the band (excluding skills already used this session)
        other_candidate_skills = [
            s for s in (candidate_skills or [])
            if normalize_skill_key(s) != normalize_skill_key(target_skill)
            and normalize_skill_key(s) not in used_skill_keys
        ]
        for level in [requested] + _nearest_levels(requested, low_bound, high_bound):
            for other_skill in other_candidate_skills:
                q = _try_pick(other_skill, level)
                if q:
                    logger.warning(
                        f"Fallback (other_candidate_skill_in_band): skill={target_skill} -> {other_skill}, "
                        f"requested_diff={requested}, served_diff={q.difficulty_level}, band=[{low_bound}, {high_bound}]"
                    )
                    return q

        # 4. Most common active skills in bank inside the band (excluding already-used skills)
        excluded_bank_keys = list(used_skill_keys | {normalize_skill_key(target_skill)})
        common_skills = db.query(
            QuestionBankQuestion.skill,
            func.count(QuestionBankQuestion.id).label("count"),
        ).filter(
            QuestionBankQuestion.is_active == True,
            QuestionBankQuestion.difficulty_level >= low_bound,
            QuestionBankQuestion.difficulty_level <= high_bound,
            ~func.lower(QuestionBankQuestion.skill).in_(excluded_bank_keys),
            ~QuestionBankQuestion.id.in_(excluded_ids) if excluded_ids else True,
        ).group_by(
            QuestionBankQuestion.skill
        ).order_by(
            func.count(QuestionBankQuestion.id).desc(),
            func.lower(QuestionBankQuestion.skill).asc(),
        ).all()

        for level in [requested] + _nearest_levels(requested, low_bound, high_bound):
            for skill_row in common_skills:
                common_skill = skill_row[0]
                q = _try_pick(common_skill, level)
                if q:
                    logger.warning(
                        f"Fallback (common_bank_skill_in_band): skill={target_skill} -> {common_skill}, "
                        f"requested_diff={requested}, served_diff={q.difficulty_level}, band=[{low_bound}, {high_bound}]"
                    )
                    return q

        # Collect any other active bank skills within <= MAX_QUESTION_LEVEL for D2 widening
        known_candidate_keys = {normalize_skill_key(s) for s in [target_skill] + other_candidate_skills}
        all_bank_skill_rows = db.query(
            QuestionBankQuestion.skill,
            func.count(QuestionBankQuestion.id).label("count"),
        ).filter(
            QuestionBankQuestion.is_active == True,
            QuestionBankQuestion.difficulty_level >= min_lvl,
            QuestionBankQuestion.difficulty_level <= cap_lvl,
            ~QuestionBankQuestion.id.in_(excluded_ids) if excluded_ids else True,
        ).group_by(
            QuestionBankQuestion.skill
        ).order_by(
            func.count(QuestionBankQuestion.id).desc(),
            func.lower(QuestionBankQuestion.skill).asc(),
        ).all()
        other_bank_skills = [
            row[0] for row in all_bank_skill_rows
            if normalize_skill_key(row[0]) not in known_candidate_keys
        ]

        # 5. D2 widening outside band (strictly <= MAX_QUESTION_LEVEL), still preferring unused session skills
        for level in _nearest_levels(requested, min_lvl, cap_lvl):
            if low_bound <= level <= high_bound:
                continue
            for fallback_skill in [target_skill] + other_candidate_skills + other_bank_skills:
                q = _try_pick(fallback_skill, level)
                if q:
                    logger.warning(
                        f"Fallback (widened_out_of_band): skill={target_skill} -> {fallback_skill}, "
                        f"requested_diff={requested}, served_diff={q.difficulty_level}, band=[{low_bound}, {high_bound}]"
                    )
                    return q

        # 6. Absolute last resort if bank has < 3 distinct skills total so selection never fails
        for level in [requested] + _nearest_levels(requested, min_lvl, cap_lvl):
            for fallback_skill in [target_skill] + (candidate_skills or []) + other_bank_skills:
                q = _try_pick(fallback_skill, level, allow_used_skill=True)
                if q:
                    logger.warning(
                        f"Fallback (last_resort_small_bank): skill={target_skill} -> {fallback_skill}, "
                        f"requested_diff={requested}, served_diff={q.difficulty_level}"
                    )
                    return q

        logger.error(
            f"All fallbacks exhausted for skill={target_skill}, requested_diff={requested}, "
            f"band=[{low_bound}, {high_bound}], max_level={cap_lvl}"
        )
        return None

    def _get_project_rotation_history(
        self,
        db: Session,
        resume_id: UUID,
        user_id: Optional[UUID],
    ) -> Tuple[
        Dict[str, Tuple[datetime, int]],
        Dict[Tuple[str, str], Tuple[datetime, int]],
        Dict[Tuple[str, str], Tuple[datetime, int]],
        Dict[Tuple[str, str], Tuple[datetime, int]],
    ]:
        """Derive LRU timestamps per project, (project, family), (project, type), and (project, tech)."""
        query = (
            db.query(
                InterviewQuestion.target_project,
                InterviewQuestion.question_family,
                InterviewQuestion.project_question_type,
                InterviewQuestion.target_entity,
                func.coalesce(
                    InterviewAnswer.created_at,
                    InterviewQuestion.served_at,
                    InterviewQuestion.created_at,
                ),
                InterviewQuestion.slot_position,
            )
            .join(InterviewSession, InterviewQuestion.session_id == InterviewSession.id)
            .outerjoin(InterviewAnswer, InterviewAnswer.question_id == InterviewQuestion.id)
            .filter(InterviewQuestion.question_type == "project")
        )
        if user_id is not None:
            query = query.filter(InterviewSession.user_id == user_id)
        else:
            query = query.filter(InterviewQuestion.resume_id == resume_id)

        proj_last: Dict[str, Tuple[datetime, int]] = {}
        fam_last: Dict[Tuple[str, str], Tuple[datetime, int]] = {}
        type_last: Dict[Tuple[str, str], Tuple[datetime, int]] = {}
        entity_last: Dict[Tuple[str, str], Tuple[datetime, int]] = {}

        for proj_name, q_fam, p_type, entity, ts, slot_pos in query.all():
            if not proj_name or ts is None:
                continue
            stamp = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
            pair = (stamp, int(slot_pos or 0))
            p_key = proj_name.strip().lower()
            if p_key not in proj_last or pair > proj_last[p_key]:
                proj_last[p_key] = pair
            if q_fam:
                fk = (p_key, q_fam.strip().lower())
                if fk not in fam_last or pair > fam_last[fk]:
                    fam_last[fk] = pair
            if p_type:
                tk = (p_key, p_type.strip().lower())
                if tk not in type_last or pair > type_last[tk]:
                    type_last[tk] = pair
            if entity:
                ek = (p_key, entity.strip().lower())
                if ek not in entity_last or pair > entity_last[ek]:
                    entity_last[ek] = pair

        return proj_last, fam_last, type_last, entity_last

    def _resolve_project_tech_metadata(
        self,
        db: Session,
        technologies: List[str],
    ) -> List[Tuple[str, str, int]]:
        """Resolve stored technologies to (name, category_lower, tier) using DB taxonomy."""
        from app.core.canonicalizer import canonicalize_entity, resolve_skill_record, resolve_skill_tier

        resolved_items: List[Tuple[str, str, int]] = []
        seen: Set[str] = set()
        for raw in technologies:
            if not isinstance(raw, str) or not raw.strip():
                continue
            clean = raw.strip()
            low = clean.lower()
            if low in seen:
                continue
            seen.add(low)
            skill_row = resolve_skill_record(db, clean)
            if skill_row is not None:
                cat = (skill_row.category or "").strip().lower()
                tier = resolve_skill_tier(skill_row)
            else:
                _, tax_cat = canonicalize_entity(clean)
                cat = (tax_cat or "").strip().lower()
                tier = 1
            resolved_items.append((clean, cat, tier))
        return resolved_items

    def _get_eligible_project_families(
        self,
        tech_meta: List[Tuple[str, str, int]],
        total_projects: int,
    ) -> List[str]:
        """Determine eligible families strictly from taxonomy categories and project metadata."""
        from app.core.config import settings

        categories = {cat for _, cat, _ in tech_meta if cat}
        cat_gates = {
            "DATABASE_CATEGORIES": {c.lower() for c in getattr(settings, "DATABASE_CATEGORIES", [])},
            "AI_ML_CATEGORIES": {c.lower() for c in getattr(settings, "AI_ML_CATEGORIES", [])},
            "SECURITY_ELIGIBLE_CATEGORIES": {c.lower() for c in getattr(settings, "SECURITY_ELIGIBLE_CATEGORIES", [])},
            "DEPLOYMENT_INFRA_CATEGORIES": {c.lower() for c in getattr(settings, "DEPLOYMENT_INFRA_CATEGORIES", [])},
        }
        api_cats = {c.lower() for c in getattr(settings, "API_BACKEND_CATEGORIES", [])}

        eligible: List[str] = []
        for family, meta in PROJECT_FAMILY_DEFINITIONS.items():
            if len(tech_meta) < meta.get("min_techs", 0):
                continue
            if total_projects < meta.get("min_projects", 0):
                continue
            gate_key = meta.get("category_gate")
            if gate_key and not (categories & cat_gates.get(gate_key, set())):
                continue
            if family == "api_data_flow" and not (categories & api_cats) and len(tech_meta) < 2:
                continue
            eligible.append(family)

        return eligible or ["architecture_design", "implementation_code", "product_evolution"]

    def _select_focus_technology_for_project(
        self,
        proj_key: str,
        tech_meta: List[Tuple[str, str, int]],
        family: str,
        q_type: str,
        entity_last_asked: Dict[Tuple[str, str], Tuple[datetime, int]],
    ) -> Optional[str]:
        """Pick focus technology by taxonomy category (hosting/IDEs only for deployment_and_devops)."""
        from app.core.config import settings

        if not tech_meta:
            return None

        infra_cats = {c.lower() for c in getattr(settings, "DEPLOYMENT_INFRA_CATEGORIES", [])}
        db_cats = {c.lower() for c in getattr(settings, "DATABASE_CATEGORIES", [])}
        ai_cats = {c.lower() for c in getattr(settings, "AI_ML_CATEGORIES", [])}
        core_cats = {c.lower() for c in getattr(settings, "CORE_PROJECT_STACK_CATEGORIES", [])}

        if q_type == "deployment_and_devops":
            candidates = [item for item in tech_meta if item[1] in infra_cats] or tech_meta
        elif family == "database_storage":
            candidates = [item for item in tech_meta if item[1] in db_cats] or [item for item in tech_meta if item[2] == 1]
        elif family == "ai_ml_specific":
            candidates = [item for item in tech_meta if item[1] in ai_cats] or [item for item in tech_meta if item[2] == 1]
        else:
            candidates = [item for item in tech_meta if item[2] == 1 and (not item[1] or item[1] in core_cats)]
            if not candidates:
                candidates = [item for item in tech_meta if item[2] == 1] or tech_meta

        epoch = datetime.min.replace(tzinfo=timezone.utc)
        candidates_sorted = sorted(
            candidates,
            key=lambda item: (
                (proj_key, item[0].lower()) in entity_last_asked,
                entity_last_asked.get((proj_key, item[0].lower()), (epoch, 0)),
                item[2],
                item[0].lower(),
            ),
        )
        return candidates_sorted[0][0]

    def _select_project_slot_assignment(
        self,
        db: Session,
        project: Project,
        all_projects: List[Project],
        difficulty: int,
        used_families: Set[str],
        family_last_asked: Dict[Tuple[str, str], Tuple[datetime, int]],
        type_last_asked: Dict[Tuple[str, str], Tuple[datetime, int]],
        entity_last_asked: Dict[Tuple[str, str], Tuple[datetime, int]],
    ) -> Tuple[str, str, Optional[str], Optional[str]]:
        """Pick LRU eligible (family, type, focus_tech, secondary_project) for one slot."""
        from app.core.config import settings

        proj_key = project.name.strip().lower()
        tech_meta = self._resolve_project_tech_metadata(db, list(project.technologies or []))
        eligible_families = self._get_eligible_project_families(tech_meta, len(all_projects))

        available_families = [f for f in eligible_families if f not in used_families] or eligible_families
        epoch = datetime.min.replace(tzinfo=timezone.utc)
        available_families.sort(
            key=lambda f: (
                (proj_key, f) in family_last_asked,
                family_last_asked.get((proj_key, f), (epoch, 0)),
                PROJECT_ARCHETYPES.index(f) if f in PROJECT_ARCHETYPES else 99,
            )
        )
        chosen_family = available_families[0]

        # Narrow eligible types inside the chosen family using taxonomy categories
        categories = {cat for _, cat, _ in tech_meta if cat}
        api_cats = {c.lower() for c in getattr(settings, "API_BACKEND_CATEGORIES", [])}
        infra_cats = {c.lower() for c in getattr(settings, "DEPLOYMENT_INFRA_CATEGORIES", [])}
        raw_types = list(PROJECT_FAMILY_DEFINITIONS[chosen_family]["types"])
        eligible_types: List[str] = []
        for t in raw_types:
            if t == "api_related" and not (categories & api_cats):
                continue
            if t == "deployment_and_devops" and not (categories & infra_cats):
                continue
            eligible_types.append(t)
        if not eligible_types:
            eligible_types = raw_types

        if difficulty <= 1 and "conceptual" in eligible_types:
            chosen_type = "conceptual"
        else:
            eligible_types.sort(
                key=lambda t: (
                    (proj_key, t) in type_last_asked,
                    type_last_asked.get((proj_key, t), (epoch, 0)),
                    raw_types.index(t),
                )
            )
            chosen_type = eligible_types[0]

        focus_tech = self._select_focus_technology_for_project(
            proj_key=proj_key,
            tech_meta=tech_meta,
            family=chosen_family,
            q_type=chosen_type,
            entity_last_asked=entity_last_asked,
        )

        secondary_proj = None
        if chosen_family == "cross_project":
            other = next((p.name for p in all_projects if p.name != project.name), None)
            secondary_proj = other

        return chosen_family, chosen_type, focus_tech, secondary_proj

    def _generate_baseline_project_question(
        self,
        target_project: str,
        target_entity: Optional[str],
        category: str,
        difficulty: int,
        position: int,
        db: Session,
        resume_id: Optional[UUID] = None,
        question_family: Optional[str] = None,
        project_question_type: Optional[str] = None,
        secondary_project: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Generate a plain-English, grounded baseline project question from stored data."""
        query = db.query(Project).filter(Project.name == target_project)
        if resume_id:
            query = query.filter(Project.resume_id == resume_id)
        project = query.first()
        if not project:
            logger.warning(f"Project not found for baseline generation: {target_project}")
            return self._get_fallback_baseline_question(category, difficulty, target_project)

        technologies = [t for t in (project.technologies or []) if isinstance(t, str) and t.strip()]
        if target_entity and target_entity.strip():
            technologies = [target_entity.strip()] + [t for t in technologies if t.strip().lower() != target_entity.strip().lower()]

        slot_index = max(0, position - 4)
        family = question_family or PROJECT_ARCHETYPES[slot_index % len(PROJECT_ARCHETYPES)]
        template, values = _select_eligible_template(
            family,
            target_project,
            technologies,
            secondary_project=secondary_project,
        )
        question_text = template.format(**values)

        is_valid, reason = validate_project_question(question_text, target_project, secondary_project=secondary_project)
        if not is_valid:
            logger.warning(f"Baseline template invalid for {target_project} ({reason}); using minimal template")
            question_text = f"In {target_project}, how does the main design keep things reliable and easy to update?"

        expected_concepts = list(technologies[:3]) if technologies else [family.replace("_", " ")]
        return {
            "question_text": question_text,
            "evidence_ids": [target_project] + technologies[:3],
            "expected_concepts": expected_concepts,
        }

    def _get_baseline_templates(self, category: str, difficulty: int) -> List[str]:
        """Return baseline templates across all families."""
        templates: List[str] = []
        for family in PROJECT_ARCHETYPES:
            templates.extend(PROJECT_TEMPLATES[family])
        return templates

    def _extract_capabilities(self, description: str, technologies: List[str]) -> List[str]:
        """Return stored evidence snippets only (no fabricated generic capability phrases)."""
        if not description:
            return []
        return [line.strip() for line in description.splitlines() if line.strip()][:5]

    def _get_fallback_baseline_question(self, category: str, difficulty: int, target_project: str) -> Dict[str, Any]:
        """Minimal template requiring only the project name."""
        return {
            "question_text": f"In {target_project}, which design trade-off matters most and how would you defend it?",
            "evidence_ids": [target_project],
            "expected_concepts": ["system design", "trade-offs", "architecture"],
        }

    def start_interview(
        self,
        db: Session,
        resume_id: Optional[UUID] = None,
        session_id: Optional[UUID] = None,
        initial_difficulty: int = 3,
        session_metadata: Optional[Dict[str, Any]] = None,
        user_id: Optional[UUID] = None
    ) -> InterviewSession:
        """
        Starts or resumes an interview session.
        Idempotent: If an active session already exists, returns it without creating duplicates.
        """
        if session_id is not None:
            session = self.get_session(session_id, db)
            if session.user_id is not None:
                if user_id is None:
                    raise HTTPException(
                        status_code=401,
                        detail="Authentication required to access this interview session."
                    )
                if session.user_id != user_id:
                    raise HTTPException(
                        status_code=403,
                        detail="Forbidden: You do not have permission to access this session."
                    )
            elif session.resume and session.resume.user_id is not None:
                if user_id is None:
                    raise HTTPException(
                        status_code=401,
                        detail="Authentication required to access this interview session."
                    )
                if session.resume.user_id != user_id:
                    raise HTTPException(
                        status_code=403,
                        detail="Forbidden: You do not have permission to access this session."
                    )

            # If session was ENDED or COMPLETED, restarting reopens it to IN_PROGRESS
            if session.status in ["ENDED", "COMPLETED"]:
                session.status = "IN_PROGRESS"
                session.completed_at = None
                if initial_difficulty:
                    session.current_difficulty = initial_difficulty
                db.commit()
                db.refresh(session)
            return session

        if resume_id is not None:
            resume = db.query(Resume).filter(Resume.id == resume_id).first()
            if not resume:
                raise HTTPException(status_code=404, detail="Resume record not found.")

            if resume.user_id is not None:
                if user_id is None:
                    raise HTTPException(
                        status_code=401,
                        detail="Authentication required to start interview with this resume."
                    )
                if resume.user_id != user_id:
                    raise HTTPException(
                        status_code=403,
                        detail="Forbidden: Cannot start interview with another user's resume."
                    )

            # Check if an active IN_PROGRESS session already exists for this resume
            active_session = (
                db.query(InterviewSession)
                .filter(
                    InterviewSession.resume_id == resume_id,
                    InterviewSession.status == "IN_PROGRESS"
                )
                .order_by(InterviewSession.started_at.desc())
                .first()
            )
            if active_session:
                logger.info(f"Returning existing active interview session {active_session.id} for resume {resume_id}")
                return active_session

            return self.create_session(
                resume_id=resume_id,
                db=db,
                initial_difficulty=initial_difficulty,
                session_metadata=session_metadata,
                user_id=user_id
            )

        raise HTTPException(
            status_code=400,
            detail="Either resume_id or session_id must be provided to start an interview."
        )

    def end_interview(
        self,
        session_id: UUID,
        db: Session,
        reason: str = "USER_COMPLETED",
        feedback_notes: Optional[str] = None
    ) -> InterviewSession:
        """Conclude an interview session without blocking on LLM calls.

        - With >= MIN_EVALUATED_ANSWERS_EARLY_END (default 4) answered slots:
          transitions atomically to EVALUATING and dispatches one parallel batch job.
        - With fewer than 4 answered slots:
          marks ABANDONED with no scoring and no level update.
        Idempotent for COMPLETED, EVALUATING, and ABANDONED sessions.
        """
        from app.core.config import settings
        from app.services.background_evaluation import dispatch_session_evaluation

        session = self.get_session(session_id, db)

        if session.status in ["COMPLETED", "EVALUATING", "ABANDONED"]:
            return session

        # If already ENDED earlier with evaluated scores, keep idempotent
        if session.status == "ENDED" and session.overall_score is not None:
            return session

        questions = query_session_questions_ordered(db, session_id)
        answers = (
            db.query(InterviewAnswer)
            .filter(InterviewAnswer.session_id == session_id)
            .all()
        )
        answers_by_question = group_answers_by_question(answers)
        answered_count = sum(1 for q in questions if answers_by_question.get(q.id))
        min_answers = getattr(settings, "MIN_EVALUATED_ANSWERS_EARLY_END", 4)

        now_utc = datetime.now(timezone.utc)
        state = dict(session.session_state or {})
        state["end_reason"] = reason
        if feedback_notes:
            state["feedback_notes"] = feedback_notes
        session.session_state = state
        session.total_questions = len(questions)
        session.completed_at = now_utc

        if answered_count < min_answers:
            session.status = "ABANDONED"
            db.commit()
            db.refresh(session)
            logger.info(
                f"Interview session {session_id} marked ABANDONED "
                f"(answered={answered_count} < min={min_answers}, reason={reason})"
            )
            return session

        db.commit()
        dispatched = dispatch_session_evaluation(session_id=session_id, db=db)
        db.refresh(session)
        logger.info(
            f"Interview session {session_id} transitioned to '{session.status}' "
            f"(answered={answered_count}, dispatched={dispatched}, reason={reason})"
        )
        return session

    def get_session(self, session_id: UUID, db: Session) -> InterviewSession:
        """
        Retrieves interview session by ID. Raises 404 if not found.
        """
        session = db.query(InterviewSession).filter(InterviewSession.id == session_id).first()
        if not session:
            raise HTTPException(
                status_code=404, 
                detail="Interview session not found. The session may have been abandoned or deleted. Please create a new session using POST /api/v1/sessions/start with a resume_id."
            )
        return session

    def associate_question(
        self,
        session_id: UUID,
        question_id: UUID,
        db: Session
    ) -> InterviewQuestion:
        """
        Associates an interview question with the specified session.
        Validates resume alignment and prevents reassignment across different sessions.
        """
        session = self.get_session(session_id, db)

        question = db.query(InterviewQuestion).filter(InterviewQuestion.id == question_id).first()
        if not question:
            raise HTTPException(status_code=404, detail="Interview question not found.")

        if question.resume_id != session.resume_id:
            raise HTTPException(
                status_code=400,
                detail="Question does not belong to the candidate resume linked to this session."
            )

        if question.session_id is not None and question.session_id != session_id:
            raise HTTPException(
                status_code=400,
                detail=f"Question is already assigned to another interview session ({question.session_id})."
            )

        if question.session_id != session_id:
            question.session_id = session_id
            db.commit()
            db.refresh(question)

            # If session was completed or ended, adding a new question reopens it to IN_PROGRESS
            if session.status in ["COMPLETED", "ENDED"]:
                session.status = "IN_PROGRESS"
                session.completed_at = None

            try:
                scorecard_aggregator.calculate_session_scorecard(db, session_id)
                self.sync_session_state(session, db)
                db.refresh(session)
            except Exception as e:
                logger.warning(f"Failed to auto-update scorecard/state for session {session_id}: {e}")

        return question

    def get_session_questions(self, session_id: UUID, db: Session) -> List[InterviewQuestion]:
        """
        Lists all interview questions linked to the specified session ordered by slot_position.
        """
        self.get_session(session_id, db)
        return query_session_questions_ordered(db, session_id)

    def build_session_response(self, session: InterviewSession, db: Session) -> SessionResponse:
        """Build a slim, read-only SessionResponse with current_question and answered counts."""
        questions = query_session_questions_ordered(db, session.id)
        answers = (
            db.query(InterviewAnswer)
            .filter(InterviewAnswer.session_id == session.id)
            .all()
        )
        answers_by_question = group_answers_by_question(answers)
        project_id_map = load_project_identifier_map(db, session.resume_id)
        current_question, answered_q, _, _ = compute_current_question_and_counts(
            session=session,
            questions=questions,
            answers_by_question=answers_by_question,
            project_id_map=project_id_map,
        )
        completed_q = sum(
            1
            for q in questions
            if any(a.status == "EVALUATED" for a in answers_by_question.get(q.id, []))
        )
        total_q = len(questions) if questions else session.total_questions

        return SessionResponse(
            id=session.id,
            resume_id=session.resume_id,
            status=session.status,
            current_difficulty=session.current_difficulty,
            overall_score=session.overall_score,
            completed_questions=completed_q,
            answered_questions=answered_q,
            total_questions=total_q,
            category_scores=dict(session.category_scores or {}),
            started_at=session.started_at,
            completed_at=session.completed_at,
            session_state={},
            question_plan=None,
            current_question=current_question,
        )

    def update_difficulty(self, session_id: UUID, new_difficulty: int, db: Session) -> InterviewSession:
        """
        Updates the adaptive difficulty level for the interview session (1 to 5).
        """
        if new_difficulty < 1 or new_difficulty > 5:
            raise HTTPException(status_code=400, detail="Difficulty level must be between 1 and 5.")

        session = self.get_session(session_id, db)
        session.current_difficulty = new_difficulty
        db.commit()
        db.refresh(session)
        logger.info(f"Updated difficulty for session {session_id} to {new_difficulty}")
        return session

    def get_interview_state(self, session_id: UUID, db: Session) -> InterviewStateResponse:
        """
        Builds a read-only, slim interview state response ordered by slot_position.
        Never mutates or commits session rows.
        """
        session = self.get_session(session_id, db)

        # 1. Retrieve questions ordered strictly by slot_position and all session answers
        questions = query_session_questions_ordered(db, session_id)
        answers = (
            db.query(InterviewAnswer)
            .filter(InterviewAnswer.session_id == session_id)
            .all()
        )
        answers_by_question = group_answers_by_question(answers)
        project_id_map = load_project_identifier_map(db, session.resume_id)

        # 2. Build AskedQuestionState list and derive evaluated topic/gap summaries in memory
        asked_questions: List[AskedQuestionState] = []
        latest_evaluated_answers: Dict[UUID, InterviewAnswer] = {}
        knowledge_gaps: List[KnowledgeGapItem] = []

        tested_skills_set: Set[str] = set()
        tested_tech_set: Set[str] = set()
        tested_rel_set: Set[str] = set()
        tested_claim_set: Set[str] = set()
        tested_proj_set: Set[str] = set()

        for q in questions:
            q_answers = answers_by_question.get(q.id, [])
            asked_state = build_asked_question_state(q, q_answers, project_id_map)
            asked_questions.append(asked_state)

            if not q_answers:
                continue

            sorted_ans = sorted(
                q_answers,
                key=lambda a: (
                    getattr(a, "attempt_number", 0) or 0,
                    a.created_at or datetime.min,
                    str(a.id),
                ),
                reverse=True,
            )
            latest_ans = sorted_ans[0]
            if latest_ans.status != "EVALUATED":
                continue

            latest_evaluated_answers[q.id] = latest_ans

            if q.target_entity:
                clean_ent = q.target_entity.strip()
                tested_tech_set.add(clean_ent)
                tested_skills_set.add(clean_ent)
            if q.target_project:
                tested_proj_set.add(q.target_project.strip())
            if q.target_relationship:
                tested_rel_set.add(q.target_relationship.strip())
            if q.targeted_claim:
                tested_claim_set.add(q.targeted_claim.strip())
            if q.expected_concepts:
                for c in q.expected_concepts:
                    if isinstance(c, str) and c.strip():
                        tested_skills_set.add(c.strip())

            missing = list(latest_ans.missing_concepts or [])
            weaknesses = list(latest_ans.weaknesses or [])
            score = latest_ans.overall_score or 0.0

            if score < 50.0:
                severity = "HIGH"
            elif score < 75.0:
                severity = "MEDIUM"
            else:
                severity = "LOW"

            non_substantive_concepts = {
                "none", "none significant", "n/a", "na", "no major omissions",
                "nothing substantive", "none noted", "nil", "nothing", "no missing concepts",
                "not applicable", "no critical omissions", "no significant omissions",
                "no omissions", "no major gaps", "none observed",
            }
            substantive_missing = [
                c for c in missing
                if isinstance(c, str)
                and c.strip().lower() not in non_substantive_concepts
                and not any(
                    c.strip().lower().startswith(p)
                    for p in ["none ", "none.", "no major", "no significant", "no critical", "nothing "]
                )
            ]

            if score < 75.0 or (score < 85.0 and len(substantive_missing) >= 1):
                topic = q.target_entity or q.target_project or q.category
                knowledge_gaps.append(
                    KnowledgeGapItem(
                        question_id=q.id,
                        category=q.category,
                        topic=topic,
                        missing_concepts=substantive_missing,
                        weaknesses=weaknesses,
                        severity=severity,
                        score=score,
                    )
                )

        # 3. Compute current_question and progress from submitted answers (never evaluation status)
        current_question, answered_q, skills_answered, projects_answered = (
            compute_current_question_and_counts(
                session=session,
                questions=questions,
                answers_by_question=answers_by_question,
                project_id_map=project_id_map,
            )
        )

        total_q = len(questions)
        completed_q = len(latest_evaluated_answers)
        progress_pct = round((answered_q / total_q) * 100, 1) if total_q > 0 else 0.0

        now_utc = datetime.now(timezone.utc)
        duration_sec = None
        if session.started_at:
            end_t = session.completed_at or now_utc
            try:
                start_t = (
                    session.started_at
                    if session.started_at.tzinfo
                    else session.started_at.replace(tzinfo=timezone.utc)
                )
                end_t = end_t if end_t.tzinfo else end_t.replace(tzinfo=timezone.utc)
                duration_sec = max(0.0, round((end_t - start_t).total_seconds(), 1))
            except TypeError:
                duration_sec = None

        progress = InterviewProgressState(
            completed_questions=completed_q,
            answered_questions=answered_q,
            skills_answered=skills_answered,
            projects_answered=projects_answered,
            total_questions=total_q,
            progress_percentage=progress_pct,
            overall_score=session.overall_score,
            category_scores=dict(session.category_scores or {}),
            status=session.status,
            duration_seconds=duration_sec,
        )

        state_dict = session.session_state or {}

        return InterviewStateResponse(
            session_id=session.id,
            resume_id=session.resume_id,
            status=session.status,
            current_difficulty=session.current_difficulty,
            started_at=session.started_at,
            completed_at=session.completed_at,
            progress=progress,
            asked_questions=asked_questions,
            tested_skills=sorted(list(tested_skills_set)),
            tested_technologies=sorted(list(tested_tech_set)),
            tested_relationships=sorted(list(tested_rel_set)),
            tested_claims=sorted(list(tested_claim_set)),
            tested_projects=sorted(list(tested_proj_set)),
            knowledge_gaps=knowledge_gaps,
            knowledge_state=None,
            session_metadata=state_dict.get("metadata", {}) if isinstance(state_dict, dict) else {},
            current_question=current_question,
        )

    def _get_project_identifier(self, project_name: str, db: Session, resume_id: UUID) -> Optional[str]:
        """Get the P1/P2/P3 identifier for a project by name."""
        if not project_name:
            return None
        project = db.query(Project).filter(
            Project.resume_id == resume_id,
            Project.name == project_name
        ).first()
        return project.project_identifier if project else None

    def sync_session_state(self, session: InterviewSession, db: Session) -> None:
        """
        Lightweight synchronization of tested topics and knowledge gaps into session_state.
        """
        try:
            questions = (
                db.query(InterviewQuestion)
                .filter(InterviewQuestion.session_id == session.id)
                .all()
            )
            tested_skills: Set[str] = set()
            tested_tech: Set[str] = set()
            tested_rel: Set[str] = set()
            tested_claims: Set[str] = set()
            tested_proj: Set[str] = set()

            for q in questions:
                if q.target_entity:
                    clean = q.target_entity.strip()
                    tested_tech.add(clean)
                    tested_skills.add(clean)
                if q.target_project:
                    tested_proj.add(q.target_project.strip())
                if q.target_relationship:
                    tested_rel.add(q.target_relationship.strip())
                if q.targeted_claim:
                    tested_claims.add(q.targeted_claim.strip())
                if q.expected_concepts:
                    for c in q.expected_concepts:
                        if isinstance(c, str) and c.strip():
                            tested_skills.add(c.strip())

            state = dict(session.session_state or {})
            state["tested_skills"] = sorted(list(tested_skills))
            state["tested_technologies"] = sorted(list(tested_tech))
            state["tested_relationships"] = sorted(list(tested_rel))
            state["tested_claims"] = sorted(list(tested_claims))
            state["tested_projects"] = sorted(list(tested_proj))
            session.session_state = state
        except Exception as e:
            logger.warning(f"Error during lightweight sync_session_state for session {session.id}: {e}")

    def get_candidate_knowledge_state(self, session_id: UUID, db: Session):
        """
        Retrieves the structured Candidate Knowledge State for a session.
        """
        from app.services.knowledge_state_service import knowledge_state_service
        return knowledge_state_service.format_knowledge_state_response(session_id=session_id, db=db)

    def reconcile_candidate_knowledge_state(self, session_id: UUID, db: Session):
        """
        Reconciles the Candidate Knowledge State by replaying all historical answers.
        """
        from app.services.knowledge_state_service import knowledge_state_service
        knowledge_state_service.reconcile_knowledge_state(session_id=session_id, db=db)
        return knowledge_state_service.format_knowledge_state_response(session_id=session_id, db=db)

    def select_and_generate_next_question(
        self,
        session_id: UUID,
        db: Session,
        request_override=None,
        background_tasks=None
    ):
        """
        Selects next adaptive question target and executes grounded RAG generation (Phase 7.3).
        """
        from app.core.config import settings
        if not settings.ADAPTIVE_SELECTION_ENABLED:
            # Per-question adaptive selection is disabled - return a simple fallback
            # This will be replaced by the new interview-level adaptation logic
            logger.info(f"ADAPTIVE_SELECTION_ENABLED is False, using simple selection for session {session_id}")
            return self._simple_next_question_selection(session_id, db, request_override)
        
        from app.services.adaptive_selection_service import adaptive_selection_engine
        return adaptive_selection_engine.select_and_generate_next_question(
            session_id=session_id,
            db=db,
            request_override=request_override,
            background_tasks=background_tasks
        )
    
    def _simple_next_question_selection(self, session_id: UUID, db: Session, request_override=None):
        """Simple question selection without per-question adaptation.
        Returns the next unanswered question from the session.
        Idempotent: fetching the current question does not advance state.
        Creates the next question on demand if it doesn't exist.
        """
        from app.schemas.adaptive_selection import AdaptiveNextQuestionResponse
        from app.models.interview import InterviewSession, InterviewQuestion, InterviewAnswer
        from datetime import datetime, timezone
        
        session = self.get_session(session_id, db)

        if session.status in ("ENDED", "COMPLETED", "ABANDONED", "EVALUATING", "EVALUATION_FAILED"):
            raise HTTPException(
                status_code=400,
                detail=f"Cannot generate next question: session is already {session.status}.",
            )
        
        # Get the question plan from session_state
        plan = (session.session_state or {}).get("question_plan", [])
        if not plan:
            return AdaptiveNextQuestionResponse(
                session_id=session_id,
                resume_id=session.resume_id,
                status="ERROR",
                message="No question plan available"
            )
        
        # Get all questions for this session using the shared slot_position ordering helper
        all_questions = query_session_questions_ordered(db, session_id)
        answers = (
            db.query(InterviewAnswer)
            .filter(InterviewAnswer.session_id == session_id)
            .all()
        )
        answers_by_question = group_answers_by_question(answers)

        # Find the lowest slot_position without a submitted answer
        current_question = None
        for q in all_questions:
            if not answers_by_question.get(q.id):
                current_question = q
                break
        
        if current_question is None:
            # All questions answered
            return AdaptiveNextQuestionResponse(
                session_id=session_id,
                resume_id=session.resume_id,
                status="BUDGET_EXHAUSTED",
                message="All questions answered"
            )
        
        # Set served_at on first fetch (idempotent)
        if current_question.served_at is None:
            current_question.served_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(current_question)
        
        # Build response from the question
        return AdaptiveNextQuestionResponse(
            session_id=session_id,
            resume_id=session.resume_id,
            status="GENERATED",
            selection=None,
            question_id=current_question.id,
            question_text=current_question.question_text,
            category=current_question.category,
            difficulty=current_question.difficulty,
            target_project=current_question.target_project,
            target_entity=current_question.target_entity,
            evidence_ids=current_question.evidence_ids or [],
            expected_concepts=current_question.expected_concepts or [],
            evidence_text=None,
            grounding_score=None,
            assessed_difficulty=current_question.difficulty,
            difficulty_rationale=current_question.rationale,
            rubric_version="v2.0-canonical-5level",
            grounding_status="PASSED",
        )

    def preview_next_question_selection(
        self,
        session_id: UUID,
        db: Session,
        request_override=None
    ):
        """
        Previews deterministic next question selection target and rationale without generating or persisting.
        """
        from app.core.config import settings
        if not settings.ADAPTIVE_SELECTION_ENABLED:
            logger.info(f"ADAPTIVE_SELECTION_ENABLED is False, using simple preview for session {session_id}")
            return self._simple_next_question_preview(session_id, db, request_override)
        
        from app.services.adaptive_selection_service import adaptive_selection_engine
        return adaptive_selection_engine.determine_next_question_target(
            session_id=session_id,
            db=db,
            request_override=request_override
        )
    
    def _simple_next_question_preview(self, session_id: UUID, db: Session, request_override=None):
        """Simple question preview without per-question adaptation."""
        from app.services.question_bank_service import get_question_bank_service
        from app.schemas.question_bank import QuestionBankSelectionRequest
        from app.models.interview import InterviewSession
        from app.schemas.adaptive_selection import NextQuestionSelectionResult, AdaptiveStrategyType
        
        session = self.get_session(session_id, db)

        if session.status in ("ENDED", "COMPLETED", "ABANDONED", "EVALUATING", "EVALUATION_FAILED"):
            raise HTTPException(
                status_code=400,
                detail=f"Cannot preview next question: session is already {session.status}.",
            )
        
        # Get the question plan from session_state
        plan = (session.session_state or {}).get("question_plan", [])
        if not plan:
            return NextQuestionSelectionResult(
                strategy=AdaptiveStrategyType.UNCOVERED_TOPIC,
                target_topic="General",
                target_entity="General",
                target_project=None,
                target_claim_id=None,
                target_relationship=None,
                category="Fundamentals",
                difficulty=session.current_difficulty,
                rationale="No question plan available, using default",
                is_follow_up=False,
                parent_question_id=None,
                consecutive_followup_count=0,
            )
        
        # Find the next unanswered question in the plan
        questions = self.get_session_questions(session_id, db)
        answered_count = len(questions)
        
        if answered_count >= len(plan):
            return NextQuestionSelectionResult(
                strategy=AdaptiveStrategyType.UNCOVERED_TOPIC,
                target_topic="General",
                target_entity="General",
                target_project=None,
                target_claim_id=None,
                target_relationship=None,
                category="Fundamentals",
                difficulty=session.current_difficulty,
                rationale="All questions answered",
                is_follow_up=False,
                parent_question_id=None,
                consecutive_followup_count=0,
            )
        
        next_plan_item = plan[answered_count]
        
        if next_plan_item["question_type"] == "skills":
            target_entity = next_plan_item.get("target_entity", "General")
            return NextQuestionSelectionResult(
                strategy=AdaptiveStrategyType.UNCOVERED_TOPIC,
                target_topic=target_entity,
                target_entity=target_entity,
                target_project=None,
                target_claim_id=None,
                target_relationship=None,
                category=next_plan_item.get("category", "Fundamentals"),
                difficulty=next_plan_item.get("difficulty", session.current_difficulty),
                rationale=f"Next skill question from plan (Q{answered_count + 1})",
                is_follow_up=False,
                parent_question_id=None,
                consecutive_followup_count=0,
            )
        else:
            # Project question
            return NextQuestionSelectionResult(
                strategy=AdaptiveStrategyType.UNCOVERED_TOPIC,
                target_topic=next_plan_item.get("target_project", "Project"),
                target_entity=next_plan_item.get("target_entity"),
                target_project=next_plan_item.get("target_project"),
                target_claim_id=None,
                target_relationship=None,
                category=next_plan_item.get("category", "Architecture"),
                difficulty=next_plan_item.get("difficulty", session.current_difficulty),
                rationale=f"Next project question from plan (Q{answered_count + 1})",
                is_follow_up=False,
                parent_question_id=None,
                consecutive_followup_count=0,
            )


session_service = InterviewSessionService()


