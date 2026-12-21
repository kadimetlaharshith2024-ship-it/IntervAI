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

# 11 distinct interview archetypes rotated across Q4-Q6 so no two slots share one
PROJECT_ARCHETYPES: List[str] = [
    "design_decision",
    "trade_off",
    "hardest_challenge",
    "failure_handling",
    "testing",
    "scaling",
    "security",
    "data_consistency",
    "debugging",
    "observability",
    "maintainability",
]

# Templates declare only real stored fields ({project}, {tech}, {alt_tech}).
# Unknown details use "how would you..." instead of claiming "you did...".
PROJECT_TEMPLATES: Dict[str, List[str]] = {
    "design_decision": [
        "In {project}, walk me through the main design decision behind using {tech} and what shaped that choice?",
        "In {project}, how would you structure the core modules around {tech} so changes stay isolated?",
        "Walk me through the overall architecture of {project} and the key design decision you would revisit first?",
    ],
    "trade_off": [
        "In {project}, what trade-off did choosing {tech} introduce alongside {alt_tech}, and how would you defend it?",
        "In {project}, what main trade-off does choosing {tech} introduce for complexity or maintenance?",
        "In {project}, which design trade-off matters most and how would you defend it?",
    ],
    "hardest_challenge": [
        "In {project}, what was the trickiest problem you would expect when building with {tech} and how would you solve it?",
        "In {project}, what is the hardest technical challenge to get right and how would you break it down?",
    ],
    "failure_handling": [
        "In {project}, how would you handle a sudden failure or timeout in the {tech} layer without losing data?",
        "In {project}, how would you design graceful error recovery if a core dependency goes down?",
    ],
    "testing": [
        "In {project}, how would you write automated tests for the {tech} layer without making the suite slow or brittle?",
        "In {project}, how would you decide which flows need unit tests versus integration tests?",
    ],
    "scaling": [
        "In {project}, what bottleneck would appear first with {tech} at ten times the current load and how would you relieve it?",
        "In {project}, how would you redesign the hottest path to handle ten times more concurrent users?",
    ],
    "security": [
        "In {project}, what security risk would you check first around {tech} and how would you mitigate it?",
        "In {project}, how would you protect user actions and data boundaries from unauthorized access?",
    ],
    "data_consistency": [
        "In {project}, how would you keep state consistent if two requests update the same {tech} record concurrently?",
        "In {project}, how would you prevent partial or duplicate writes when a request retries midway?",
    ],
    "debugging": [
        "In {project}, if requests suddenly slowed down in the {tech} layer, how would you isolate the root cause?",
        "In {project}, how would you track down an intermittent bug that only appears under concurrent traffic?",
    ],
    "observability": [
        "In {project}, which logs or metrics would you add around {tech} to catch failures before users report them?",
        "In {project}, what health signals would you monitor to confirm the system is running correctly?",
    ],
    "maintainability": [
        "In {project}, how would you keep the {tech} code maintainable as more contributors add features?",
        "In {project}, what refactor would you prioritize first to make future changes safer and easier to review?",
    ],
}


def validate_project_question(
    text: str,
    project_name: str,
    existing_texts: Optional[List[str]] = None,
    max_words: int = 45,
) -> Tuple[bool, str]:
    """Check project question structure only (no phrase stoplists)."""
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
        return False, "Must be a single focused question ending with '?'"

    word_count = len(cleaned.split())
    if word_count < 8:
        return False, f"Too short ({word_count} words)"
    if word_count > max_words:
        return False, f"Too long ({word_count} words, max {max_words})"

    if existing_texts:
        norm = re.sub(r"\s+", " ", cleaned.lower()).strip()
        for other in existing_texts:
            other_norm = re.sub(r"\s+", " ", (other or "").lower()).strip()
            if norm == other_norm:
                return False, "Duplicate question in session"

    return True, ""


def _select_eligible_template(
    archetype: str,
    project_name: str,
    technologies: List[str],
) -> Tuple[str, Dict[str, str]]:
    """Pick the first template whose required fields are all stored and non-empty."""
    clean_techs = [t.strip() for t in technologies if isinstance(t, str) and t.strip()]
    available: Dict[str, str] = {"project": project_name.strip()}
    if len(clean_techs) >= 1:
        available["tech"] = clean_techs[0]
    if len(clean_techs) >= 2:
        available["alt_tech"] = clean_techs[1]

    candidates = PROJECT_TEMPLATES.get(archetype) or PROJECT_TEMPLATES["design_decision"]
    for template in candidates:
        placeholders = set(re.findall(r"\{(\w+)\}", template))
        if all(ph in available and available[ph] for ph in placeholders):
            return template, available

    minimal = f"In {project_name}, which design trade-off matters most and how would you defend it?"
    return minimal, {"project": project_name.strip()}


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
    archetype: str,
    db_factory: Optional[Any] = None,
    provider_override: Optional[Any] = None,
) -> Dict[str, Any]:
    """Generate a grounded LLM question for one project slot and CAS-swap it in.

    Only updates the row if served_at IS NULL, version matches, and no answer exists.
    Never leaves a slot empty: keeps the baseline question intact on any error.
    """
    from app.core.config import settings
    from app.core.database import SessionLocal
    from app.services.llm.factory import get_llm_provider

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

        other_texts = [
            row[0]
            for row in db.query(InterviewQuestion.question_text)
            .filter(
                InterviewQuestion.session_id == session_id,
                InterviewQuestion.id != question_id,
            )
            .all()
        ]

        tech_list = [t for t in (project.technologies or []) if isinstance(t, str) and t.strip()]
        evidence_lines = [e for e in (project.evidence_texts or []) if isinstance(e, str) and e.strip()][:5]
        facts_block = "\n".join(f"- {line}" for line in evidence_lines) or "- (no bullet details stored)"
        tech_text = ", ".join(tech_list) if tech_list else "(none listed)"

        system_instruction = (
            "You are a technical interviewer. Output ONLY valid JSON with keys "
            "\"question_text\" (string) and \"expected_concepts\" (array of 2-4 short strings). "
            "Rules: write exactly one open-ended question, at most 45 words, ending with '?'. "
            "Include the exact project name. Use only the stored project facts; never invent "
            "features, metrics, or technologies. If a detail is unknown, ask 'how would you...'."
        )
        prompt = (
            f"Project name: {project.name}\n"
            f"Stored technologies: {tech_text}\n"
            f"Stored facts:\n{facts_block}\n"
            f"Target archetype: {archetype.replace('_', ' ')}\n"
            f"Difficulty level: {slot.difficulty} (1=fundamentals, 2=application, 3=implementation, 4=architecture, 5=advanced)\n"
            f"Avoid repeating these questions:\n"
            + ("\n".join(f"- {t}" for t in other_texts) if other_texts else "- (none)")
        )

        provider = provider_override or get_llm_provider(role="generation")
        gen_result = provider.generate_structured(
            prompt=prompt,
            system_instruction=system_instruction,
            temperature=0.2,
            timeout=getattr(settings, "LLM_REQUEST_TIMEOUT", 20.0),
        )
        payload = gen_result.parsed_json or {}
        candidate_text = str(payload.get("question_text") or payload.get("question") or "").strip()

        is_valid, invalid_reason = validate_project_question(
            text=candidate_text,
            project_name=project.name,
            existing_texts=other_texts,
        )
        if not is_valid:
            db.execute(
                update(InterviewQuestion)
                .where(
                    InterviewQuestion.id == question_id,
                    InterviewQuestion.served_at.is_(None),
                    InterviewQuestion.version == expected_version,
                )
                .values(generation_error=f"LLM rejected by validator: {invalid_reason}"[:500])
            )
            db.commit()
            return {"upgraded": False, "reason": invalid_reason}

        raw_concepts = payload.get("expected_concepts")
        updated_concepts = (
            [str(c).strip() for c in raw_concepts if str(c).strip()][:5]
            if isinstance(raw_concepts, list) and raw_concepts
            else list(slot.expected_concepts or [])
        )

        has_answer = exists().where(InterviewAnswer.question_id == InterviewQuestion.id)
        updated = db.execute(
            update(InterviewQuestion)
            .where(
                InterviewQuestion.id == question_id,
                InterviewQuestion.served_at.is_(None),
                InterviewQuestion.version == expected_version,
                ~has_answer,
            )
            .values(
                question_text=candidate_text,
                source="llm",
                version=expected_version + 1,
                expected_concepts=updated_concepts,
                generation_error=None,
            )
        )
        db.commit()
        if updated.rowcount == 0:
            return {"upgraded": False, "reason": "cas_conflict"}
        return {"upgraded": True, "archetype": archetype, "question_text": candidate_text}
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
                prior_sessions = (
                    db.query(InterviewSession)
                    .filter(InterviewSession.resume_id == resume_id)
                    .count()
                )
                offset = max(0, prior_sessions - 1)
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
                for idx, slot in enumerate(project_slots):
                    archetype = PROJECT_ARCHETYPES[(offset + idx) % len(PROJECT_ARCHETYPES)]
                    pool.submit(
                        upgrade_project_slot_with_llm,
                        session.id,
                        slot.id,
                        slot.version,
                        archetype,
                    )
                    logger.info(
                        f"Dispatched CAS LLM upgrade for Q{slot.slot_position} "
                        f"(archetype={archetype}, session={session.id})"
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

        chosen_skills = [ordered_skills[i % len(ordered_skills)] for i in range(3)]
        unique_chosen = list(dict.fromkeys(ordered_skills[:3]))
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

        # 5. Generate Q4-Q6: Project-based questions at overall_level (clipped to MAX_QUESTION_LEVEL)
        project_question_count = 0
        # Use 1 question per project for the first 3 projects (Q4, Q5, Q6)
        for proj in projects[:3]:
            project_question_count += 1
            position = 3 + project_question_count
            areas = proj.structured_summary or ""
            # Determine focus areas from project
            if "API" in areas.upper() or "REST" in areas.upper() or "GRAPHQL" in areas.upper():
                focus_areas = ["Architecture", "Implementation", "Security", "Performance"]
            elif "DATABASE" in areas.upper() or "POSTGRES" in areas.upper() or "SQL" in areas.upper():
                focus_areas = ["Architecture", "Implementation", "Performance", "Trade-Offs"]
            elif "REACT" in areas.upper() or "FRONTEND" in areas.upper() or "UI" in areas.upper():
                focus_areas = ["Architecture", "Implementation", "Security", "Performance"]
            else:
                focus_areas = ["Architecture", "Implementation", "Trade-Offs", "Security"]
            
            category = focus_areas[0]  # Use first focus area for the single question per project
            
            plan.append(SessionQuestionPlanItem(
                position=position,
                question_type="project",
                target_project=proj.name,
                target_entity=proj.technologies[0] if proj.technologies else None,
                category=category,
                difficulty=overall_level
            ))
        
        # If not enough projects, fill with remaining projects or general project questions
        if project_question_count < 3 and projects:
            # Cycle through available projects
            proj_idx = 0
            while project_question_count < 3:
                proj = projects[proj_idx % len(projects)]
                project_question_count += 1
                position = 3 + project_question_count
                focus_areas = ["Architecture", "Implementation", "Trade-Offs", "Security"]
                category = focus_areas[(project_question_count - 1) % len(focus_areas)]
                
                plan.append(SessionQuestionPlanItem(
                    position=position,
                    question_type="project",
                    target_project=proj.name,
                    target_entity=proj.technologies[0] if proj.technologies else None,
                    category=category,
                    difficulty=overall_level
                ))
                proj_idx += 1
        elif project_question_count < 3:
            # No projects available - fill with generic project questions
            focus_areas = ["Architecture", "Implementation", "Trade-Offs", "Security"]
            for i in range(3 - project_question_count):
                project_question_count += 1
                position = 3 + project_question_count
                plan.append(SessionQuestionPlanItem(
                    position=position,
                    question_type="project",
                    target_project="Candidate Experience",
                    target_entity=None,
                    category=focus_areas[i % len(focus_areas)],
                    difficulty=overall_level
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
            # Project question - create baseline READY record with generated question text
            baseline_question = self._generate_baseline_project_question(
                target_project=target_project,
                target_entity=target_entity,
                category=category,
                difficulty=difficulty,
                position=position,
                db=db,
                resume_id=session.resume_id
            )
            interview_q = InterviewQuestion(
                id=uuid4(),
                session_id=session.id,
                resume_id=session.resume_id,
                question_text=baseline_question["question_text"],
                difficulty=difficulty,
                category=category,
                question_type="project",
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
                # Project question - create baseline READY record with generated question text
                baseline_question = self._generate_baseline_project_question(
                    target_project=target_project,
                    target_entity=target_entity,
                    category=category,
                    difficulty=difficulty,
                    position=position,
                    db=db,
                    resume_id=session.resume_id
                )
                interview_q = InterviewQuestion(
                    id=uuid4(),
                    session_id=session.id,
                    resume_id=session.resume_id,
                    question_text=baseline_question["question_text"],
                    difficulty=difficulty,
                    category=category,
                    question_type="project",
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


    def _order_candidate_skills(
        self,
        db: Session,
        resume_id: UUID,
        projects: List[Project],
        user_id: Optional[UUID],
        max_level: int,
    ) -> List[str]:
        """Order resume skills by prominence, then least recently tested, then lowercase key."""
        from app.core.canonicalizer import normalize_skill_key, resolve_skill_record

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

        # Track when this user was last tested on each skill (skill slots only)
        last_tested_by_skill: Dict[int, datetime] = {}
        if user_id is not None:
            past_rows = (
                db.query(
                    InterviewQuestion.target_entity,
                    InterviewQuestion.slot_type,
                    InterviewQuestion.question_type,
                    InterviewQuestion.slot_position,
                    func.coalesce(InterviewQuestion.served_at, InterviewQuestion.created_at),
                )
                .join(InterviewSession, InterviewQuestion.session_id == InterviewSession.id)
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
                prev = last_tested_by_skill.get(resolved.id)
                if prev is None or stamp > prev:
                    last_tested_by_skill[resolved.id] = stamp

        # Keep only assessable skills that have active questions within max_level
        epoch = datetime.min.replace(tzinfo=timezone.utc)
        eligible: List[Tuple[float, bool, datetime, str, str]] = []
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
            prominence = project_mentions.get(skill.id, 0.0) + float(rs.extraction_confidence or 0.0)
            last_tested = last_tested_by_skill.get(skill.id)
            eligible.append((
                -prominence,
                last_tested is not None,
                last_tested or epoch,
                normalize_skill_key(skill.canonical_name),
                skill.canonical_name,
            ))

        eligible.sort()
        return [item[4] for item in eligible]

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
        qb_service = get_question_bank_service(db)

        def _try_pick(skill_name: str, level: int):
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

        # 3. Another candidate skill inside the band (avoid breaking band)
        other_candidate_skills = [
            s for s in (candidate_skills or [])
            if s.lower() != target_skill.lower()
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

        # 4. Most common active skills in bank inside the band
        common_skills = db.query(
            QuestionBankQuestion.skill,
            func.count(QuestionBankQuestion.id).label("count"),
        ).filter(
            QuestionBankQuestion.is_active == True,
            QuestionBankQuestion.difficulty_level >= low_bound,
            QuestionBankQuestion.difficulty_level <= high_bound,
            func.lower(QuestionBankQuestion.skill) != target_skill.lower(),
            ~QuestionBankQuestion.id.in_(excluded_ids) if excluded_ids else True,
        ).group_by(
            QuestionBankQuestion.skill
        ).order_by(
            func.count(QuestionBankQuestion.id).desc(),
            func.lower(QuestionBankQuestion.skill).asc(),
        ).limit(10).all()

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

        # 5. Last resort outside the band (still clipped to <= MAX_QUESTION_LEVEL)
        for adj_diff in _nearest_levels(requested, min_lvl, cap_lvl):
            if low_bound <= adj_diff <= high_bound:
                continue
            q = _try_pick(target_skill, adj_diff)
            if q:
                logger.warning(
                    f"Fallback (same_skill_out_of_band): skill={target_skill}, requested_diff={requested}, "
                    f"served_diff={q.difficulty_level}, band=[{low_bound}, {high_bound}]"
                )
                return q

        logger.error(
            f"All fallbacks exhausted for skill={target_skill}, requested_diff={requested}, "
            f"band=[{low_bound}, {high_bound}], max_level={cap_lvl}"
        )
        return None

    def _generate_baseline_project_question(
        self,
        target_project: str,
        target_entity: Optional[str],
        category: str,
        difficulty: int,
        position: int,
        db: Session,
        resume_id: Optional[UUID] = None
    ) -> Dict[str, Any]:
        """Generate a grounded baseline project question using eligibility rules (no fillers)."""
        query = db.query(Project).filter(Project.name == target_project)
        if resume_id:
            query = query.filter(Project.resume_id == resume_id)
        project = query.first()
        if not project:
            logger.warning(f"Project not found for baseline generation: {target_project}")
            return self._get_fallback_baseline_question(category, difficulty, target_project)

        # Copy list so ORM attribute is never mutated in memory
        technologies = [t for t in (project.technologies or []) if isinstance(t, str) and t.strip()]
        if target_entity and target_entity.strip() and target_entity not in technologies:
            technologies.insert(0, target_entity.strip())

        # Rotate strictly across distinct archetypes for slots 4, 5, 6
        slot_index = max(0, position - 4)
        archetype = PROJECT_ARCHETYPES[slot_index % len(PROJECT_ARCHETYPES)]
        template, values = _select_eligible_template(archetype, target_project, technologies)
        question_text = template.format(**values)

        is_valid, reason = validate_project_question(question_text, target_project)
        if not is_valid:
            logger.warning(f"Baseline template invalid for {target_project} ({reason}); using minimal template")
            question_text = f"In {target_project}, which design trade-off matters most and how would you defend it?"

        expected_concepts = list(technologies[:3]) if technologies else [archetype.replace("_", " ")]
        return {
            "question_text": question_text,
            "evidence_ids": [target_project] + technologies[:3],
            "expected_concepts": expected_concepts,
        }

    def _get_baseline_templates(self, category: str, difficulty: int) -> List[str]:
        """Return baseline templates across all 11 archetypes."""
        templates: List[str] = []
        for archetype in PROJECT_ARCHETYPES:
            templates.extend(PROJECT_TEMPLATES[archetype])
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


