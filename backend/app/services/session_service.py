import logging
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import List, Optional, Dict, Any, Set
from uuid import UUID, uuid4
from fastapi import HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import func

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
)
from app.services.evaluation.scorecard import scorecard_aggregator
from app.services.fallback_logging import check_session_skill_coverage
from app.services.adaptive_selection_service import adaptive_selection_engine
from app.services.user_skill_level_service import get_user_skill_level_service

logger = logging.getLogger(__name__)

# Track active executors for graceful shutdown
_active_executors: List[ThreadPoolExecutor] = []


def register_executor(executor: ThreadPoolExecutor):
    """Register an executor for graceful shutdown tracking."""
    _active_executors.append(executor)


def shutdown_session_service_pools():
    """Gracefully shutdown all tracked executors."""
    global _active_executors
    logger.info(f"Shutting down {len(_active_executors)} session service executors...")
    for executor in _active_executors:
        try:
            executor.shutdown(wait=True)
        except Exception as e:
            logger.warning(f"Executor shutdown warning: {e}")
    _active_executors.clear()


def mark_abandoned_sessions(db: Session) -> int:
    """
    Background job to mark IN_PROGRESS sessions as ABANDONED if they have been
    inactive for longer than the configured threshold.
    
    Returns the number of sessions marked as abandoned.
    """
    from app.core.config import settings
    from datetime import timedelta
    
    cutoff_time = datetime.now(timezone.utc) - timedelta(hours=settings.SESSION_ABANDONMENT_HOURS)
    
    # Find IN_PROGRESS sessions that haven't been updated since cutoff
    abandoned_sessions = db.query(InterviewSession).filter(
        InterviewSession.status == "IN_PROGRESS",
        InterviewSession.updated_at < cutoff_time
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
        logger.info(f"Marked session {session.id} as ABANDONED (inactive since {session.updated_at})")
    
    if count > 0:
        db.commit()
        logger.info(f"Marked {count} sessions as ABANDONED")
    
    return count


def schedule_abandonment_check():
    """
    Schedule the abandonment check to run periodically.
    This should be called from a background scheduler (e.g., APScheduler).
    """
    from app.core.database import SessionLocal
    db = SessionLocal()
    try:
        count = mark_abandoned_sessions(db)
        return count
    finally:
        db.close()

    logger.info("Session service pools shutdown complete")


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
                session_state["question_plan"] = [item.model_dump() for item in question_plan]
                session.session_state = session_state
                flag_modified(session, "session_state")
                # Also store total_questions as 6
                session.total_questions = 6
                
                # Create InterviewQuestion records for all 6 slots (P3: slots 1-3 READY, slots 4-6 baseline PENDING)
                self._create_questions_from_plan(session, question_plan, db)
            except Exception as e:
                import traceback
                logger.warning(f"Failed to generate question plan for session {session.id}: {e}\n{traceback.format_exc()}")
        else:
            session.total_questions = 0

        db.commit()
        db.refresh(session)

        # Dispatch background project question generation for slots 4-6 (Q4-Q6)
        # These run in parallel on a bounded thread pool while candidate answers Q1-Q3
        try:
            from app.services.adaptive_selection_service import background_generate_project_question
            from app.core.config import settings
            from concurrent.futures import ThreadPoolExecutor
            
            # Bounded thread pool for background project question generation (max 3 workers)
            max_workers = getattr(settings, "BACKGROUND_GENERATION_MAX_WORKERS", 3)
            
            # Create executor and register for graceful shutdown
            executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="bg-proj-gen")
            register_executor(executor)
            
            # Trigger background generation for Q4, Q5, Q6 (indices 0, 1, 2)
            def _bg_gen(idx, version):
                try:
                    from app.core.database import SessionLocal
                    db_bg = SessionLocal()
                    try:
                        background_generate_project_question(session.id, version, idx)
                    finally:
                        db_bg.close()
                except Exception as e:
                    logger.warning(f"Background project question {idx} generation failed: {e}")
            
            for project_question_index in range(3):
                expected_version = adaptive_selection_engine._get_state_version(session, db)
                executor.submit(_bg_gen, project_question_index, expected_version)
                logger.info(f"Dispatched background project question generation for Q{project_question_index + 4} (session {session.id})")
        except Exception as e:
            logger.warning(f"Failed to dispatch background project question generation: {e}")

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
        - Q1-Q3: Skills-based questions (from Question Bank - centralized curated questions)
        - Q4-Q6: Project-based questions (from Projects section - LLM generated)
        
        The plan is generated based on the resume's extracted skills and projects.
        Q1-Q3 are ALWAYS skill-based from the Question Bank. NEVER fall back to project questions.
        
        Q1-3 difficulties follow a ramp around the user's base level per skill (base-1, base, base+1).
        Q4-6 use the user's overall level.
        """
        from app.core.canonicalizer import canonicalize_entity
        from app.services.question_bank_service import question_bank_service
        from app.schemas.question_bank import QuestionBankSelectionRequest
        from app.services.user_skill_level_service import get_user_skill_level_service
        
        plan: List[SessionQuestionPlanItem] = []
        
        # 1. Get skills from resume
        resume_skills = (
            db.query(ResumeSkill, Skill)
            .join(Skill, ResumeSkill.skill_id == Skill.id)
            .filter(ResumeSkill.resume_id == resume_id)
            .all()
        )
        
        # Extract skill names for question bank selection
        skill_names = [s.canonical_name for rs, s in resume_skills]
        
        # If no skills extracted from resume, fall back to most common skills in question bank
        if not skill_names:
            # Get top 5 skills by question count in bank
            top_skills = db.query(
                QuestionBankQuestion.skill,
                func.count(QuestionBankQuestion.id).label('count')
            ).filter(
                QuestionBankQuestion.is_active == True
            ).group_by(
                QuestionBankQuestion.skill
            ).order_by(
                func.count(QuestionBankQuestion.id).desc()
            ).limit(5).all()
            
            skill_names = [s.skill for s in top_skills] if top_skills else ["Python", "JavaScript", "Java"]
            logger.warning(f"No skills extracted from resume {resume_id}, using fallback skills: {skill_names}")
        
        # 2. Get projects from resume
        projects = db.query(Project).filter(Project.resume_id == resume_id).order_by(Project.project_identifier).all()
        
        # 3. Generate Q1-Q3: Skills-based questions from Question Bank (ALWAYS)
        # Q1-Q3 MUST be skill-based from the Question Bank - NEVER fall back to project questions
        # Use user's skill levels for difficulty ramp
        if skill_levels is None:
            skill_levels = {}
        
        # Calculate Q1-3 difficulties per skill (ramp: base-1, base, base+1)
        q1_q3_difficulties = {}
        for skill_name in skill_names:
            base_level = skill_levels.get(skill_name, initial_difficulty)
            q1_q3_difficulties[skill_name] = [
                max(1, min(5, base_level - 1)),
                base_level,
                max(1, min(5, base_level + 1)),
            ]
        
        skills_question_count = 0
        selected_questions = []  # Track selected questions to avoid duplicates
        
        # Try to select questions for each of the 3 skill slots
        for i in range(1, 4):
            # Determine target skill for this slot (cycle through skills)
            target_skill = skill_names[(i - 1) % len(skill_names)]
            target_difficulty = q1_q3_difficulties.get(target_skill, [initial_difficulty] * 3)[(i - 1) % 3]
            
            # Try to select a question for this skill at this difficulty
            question = self._select_question_for_skill_slot(
                db=db,
                target_skill=target_skill,
                target_difficulty=target_difficulty,
                selected_questions=selected_questions,
                candidate_id=user_id
            )
            
            if question:
                selected_questions.append(question)
                plan.append(SessionQuestionPlanItem(
                    position=i,
                    question_type="skills",
                    target_entity=question.skill,
                    category=question.topic,
                    difficulty=target_difficulty,
                    source="bank",
                    source_question_id=question.id,
                ))
                skills_question_count += 1
            else:
                logger.error(f"Question bank missing questions for slot {i} for skill {target_skill} at difficulty {target_difficulty}")
        
        # Q1-Q3 MUST be skill-based - NO FALLBACK to project questions
        # If question bank doesn't have enough questions, we still create placeholders
        # with skill-based type and log the issue for monitoring
        if skills_question_count < 3:
            logger.error(f"Question bank insufficient for 3 skill questions (got {skills_question_count}/3). "
                        f"Skills requested: {skill_names}. Session will have reduced skill questions.")
            
            # Fill remaining slots with skill-based placeholders (will be filled by next-question with fallback)
            while skills_question_count < 3:
                skills_question_count += 1
                position = skills_question_count
                target_skill = skill_names[(position - 1) % len(skill_names)]
                base_level = skill_levels.get(target_skill, initial_difficulty)
                difficulty = max(1, min(5, base_level - 1 + (position - 1)))
                
                plan.append(SessionQuestionPlanItem(
                    position=position,
                    question_type="skills",
                    target_entity=target_skill,
                    category="Fundamentals",
                    difficulty=difficulty
                ))
        
        # 4. Generate Q4-Q6: Project-based questions
        # Use overall level for project questions
        overall_level = initial_difficulty
        if user_id:
            skill_service = get_user_skill_level_service(db)
            overall_level = skill_service.get_user_overall_level(user_id) or initial_difficulty
        
        project_question_count = 0
        for proj in projects:
            if project_question_count >= 3:
                break
            # Each project can contribute 1-2 questions
            questions_from_this_project = min(2, 3 - project_question_count)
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
            
            for i in range(questions_from_this_project):
                project_question_count += 1
                position = 3 + project_question_count
                category = focus_areas[i % len(focus_areas)]
                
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
        from app.services.question_bank_service import question_bank_service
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
                # Project question - create baseline PENDING record
                # The baseline will be upgraded by background job
                interview_q = InterviewQuestion(
                    id=uuid4(),
                    session_id=session.id,
                    resume_id=session.resume_id,
                    question_text="",  # Will be filled by baseline generator or LLM upgrade
                    difficulty=difficulty,
                    category=category,
                    question_type="project",
                    target_entity=target_entity,
                    target_project=target_project,
                    slot_status="PENDING",
                    slot_position=position,
                    source="baseline",
                    source_question_id=None,
                    slot_type="project",
                    evidence_ids=[],
                    expected_concepts=[],
                    rationale="Baseline project question - will be generated",
                    created_at=datetime.now(timezone.utc),
                    version=1,
                )
                db.add(interview_q)
            else:
                # Placeholder for skill question without bank question
                interview_q = InterviewQuestion(
                    id=uuid4(),
                    session_id=session.id,
                    resume_id=session.resume_id,
                    question_text="",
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
                    expected_concepts=[],
                    rationale="Placeholder - question bank missing",
                    created_at=datetime.now(timezone.utc),
                    version=1,
                )
                db.add(interview_q)
        
        db.flush()


    def _select_question_for_skill_slot(
        self,
        db: Session,
        target_skill: str,
        target_difficulty: int,
        selected_questions: List,
        candidate_id: Optional[UUID] = None
    ):
        """
        Select a question for a skill slot with fallback logic:
        1. Try exact (skill, difficulty) match
        2. Fallback to adjacent difficulty (lower first, then higher) of SAME skill
        3. Fallback to another skill of the candidate (with same level preference)
        4. Fallback to most common skills in bank
        Logs every fallback with skill, requested level, served level.
        """
        from app.services.question_bank_service import question_bank_service
        from app.schemas.question_bank import QuestionBankSelectionRequest
        from uuid import UUID
        
        # Handle both QuestionBankQuestion objects and UUIDs
        excluded_ids = set()
        for q in selected_questions:
            if isinstance(q, UUID):
                excluded_ids.add(q)
            else:
                excluded_ids.add(q.id)
        
        # Try exact match first
        selection_result = question_bank_service.select_questions_for_candidate(
            db,
            QuestionBankSelectionRequest(
                candidate_skills=[target_skill],
                difficulties=[target_difficulty],
                count=1,
                candidate_id=candidate_id,
                exclude_question_ids=list(excluded_ids),
                fallback_to_adjacent_levels=False
            )
        )
        
        if selection_result.slots and selection_result.slots[0].question:
            q = selection_result.slots[0].question
            logger.info(f"Selected exact match: skill={target_skill}, requested_diff={target_difficulty}, served_diff={q.difficulty_level}")
            return q
        
        # Fallback 1: Adjacent difficulty of SAME skill (lower first, then higher)
        for delta in [-1, 1, -2, 2]:
            adj_diff = max(1, min(5, target_difficulty + delta))
            if adj_diff == target_difficulty:
                continue
            selection_result = question_bank_service.select_questions_for_candidate(
                db,
                QuestionBankSelectionRequest(
                    candidate_skills=[target_skill],
                    difficulties=[adj_diff],
                    count=1,
                    candidate_id=candidate_id,
                    exclude_question_ids=list(excluded_ids),
                    fallback_to_adjacent_levels=False
                )
            )
            if selection_result.slots and selection_result.slots[0].question:
                q = selection_result.slots[0].question
                logger.warning(f"Fallback: skill={target_skill}, requested_diff={target_difficulty}, served_diff={q.difficulty_level} (adjacent)")
                return q
        
        # Fallback 2: Another skill of the candidate (cycle through other skills)
        # Get all skills from the question bank that have questions at this difficulty
        from app.models.question_bank import QuestionBankQuestion
        from sqlalchemy import func
        
        # Get skills that have questions at target_difficulty (excluding already used)
        other_skills = db.query(QuestionBankQuestion.skill).filter(
            QuestionBankQuestion.is_active == True,
            QuestionBankQuestion.difficulty_level == target_difficulty,
            QuestionBankQuestion.skill != target_skill,
            ~QuestionBankQuestion.id.in_(excluded_ids) if excluded_ids else True
        ).distinct().limit(5).all()
        
        for skill_row in other_skills:
            other_skill = skill_row[0]
            selection_result = question_bank_service.select_questions_for_candidate(
                db,
                QuestionBankSelectionRequest(
                    candidate_skills=[other_skill],
                    difficulties=[target_difficulty],
                    count=1,
                    candidate_id=candidate_id,
                    exclude_question_ids=list(excluded_ids),
                    fallback_to_adjacent_levels=False
                )
            )
            if selection_result.slots and selection_result.slots[0].question:
                q = selection_result.slots[0].question
                logger.warning(f"Fallback: skill={target_skill} -> {other_skill}, requested_diff={target_difficulty}, served_diff={q.difficulty_level} (different skill)")
                return q
        
        # Fallback 3: Most common skills in bank at any difficulty
        common_skills = db.query(
            QuestionBankQuestion.skill,
            func.count(QuestionBankQuestion.id).label('count')
        ).filter(
            QuestionBankQuestion.is_active == True,
            QuestionBankQuestion.skill != target_skill,
            ~QuestionBankQuestion.id.in_(excluded_ids) if excluded_ids else True
        ).group_by(QuestionBankQuestion.skill).order_by(
            func.count(QuestionBankQuestion.id).desc()
        ).limit(10).all()
        
        for skill_row in common_skills:
            common_skill = skill_row[0]
            selection_result = question_bank_service.select_questions_for_candidate(
                db,
                QuestionBankSelectionRequest(
                    candidate_skills=[common_skill],
                    difficulties=[target_difficulty],
                    count=1,
                    candidate_id=candidate_id,
                    exclude_question_ids=list(excluded_ids),
                    fallback_to_adjacent_levels=True
                )
            )
            if selection_result.slots and selection_result.slots[0].question:
                q = selection_result.slots[0].question
                logger.warning(f"Fallback: skill={target_skill} -> {common_skill}, requested_diff={target_difficulty}, served_diff={q.difficulty_level} (common skill)")
                return q
        
        # Ultimate fallback: return any available question
        logger.error(f"All fallbacks exhausted for skill={target_skill}, diff={target_difficulty}")
        return None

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
        """
        Ends an interview session, calculates final scorecard aggregation,
        and transitions the status to COMPLETED (if all questions evaluated) or ENDED.
        Idempotent: Repeated end calls return the already ended session safely.
        
        Also updates user skill levels based on the session results (if COMPLETED).
        """
        session = self.get_session(session_id, db)

        # If already concluded, return safely (idempotent)
        if session.status in ["ENDED", "COMPLETED"]:
            return session

        # Calculate scorecard on all answers submitted so far
        try:
            scorecard_aggregator.calculate_session_scorecard(db, session_id)
            db.refresh(session)
        except Exception as e:
            logger.warning(f"Error calculating scorecard during session {session_id} conclusion: {e}")

        # Transition status
        now_utc = datetime.now(timezone.utc)
        if session.total_questions > 0 and session.completed_questions == session.total_questions:
            session.status = "COMPLETED"
        else:
            session.status = "ENDED"

        session.completed_at = now_utc

        # Persist conclusion metadata in session_state
        state = dict(session.session_state or {})
        state["end_reason"] = reason
        if feedback_notes:
            state["feedback_notes"] = feedback_notes
        session.session_state = state

        # Sync full state
        self.sync_session_state(session, db)

        db.commit()
        db.refresh(session)
        
        # Update user skill levels for COMPLETED or ENDED sessions (if enough answers evaluated)
        if session.status in ["COMPLETED", "ENDED"] and session.user_id:
            try:
                from app.services.user_skill_level_service import get_user_skill_level_service
                skill_service = get_user_skill_level_service(db)
                result = skill_service.update_levels_from_session(session_id)
                if result.get("success"):
                    logger.info(f"Updated user skill levels for session {session_id}: {result}")
                elif result.get("skipped"):
                    logger.info(f"Skipped level update for session {session_id}: {result.get('reason')}")
                else:
                    logger.warning(f"Failed to update skill levels for session {session_id}: {result.get('error')}")
            except Exception as e:
                logger.warning(f"Error updating skill levels for session {session_id}: {e}")

        logger.info(f"Interview session {session_id} concluded with status '{session.status}' (reason={reason})")
        return session

    def get_session(self, session_id: UUID, db: Session) -> InterviewSession:
        """
        Retrieves interview session by ID. Raises 404 if not found.
        """
        session = db.query(InterviewSession).filter(InterviewSession.id == session_id).first()
        if not session:
            raise HTTPException(status_code=404, detail="Interview session not found.")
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
        Lists all interview questions linked to the specified session in chronological order.
        """
        self.get_session(session_id, db)
        return (
            db.query(InterviewQuestion)
            .filter(InterviewQuestion.session_id == session_id)
            .order_by(InterviewQuestion.created_at.asc())
            .all()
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
        Builds the comprehensive interview state response, including asked questions,
        answer attempt integration, tested skills/technologies/relationships/claims,
        knowledge gaps, and overall progress. Synchronizes state to PostgreSQL.
        """
        session = self.get_session(session_id, db)

        # Ensure active in-progress session without explicit end_reason is not prematurely marked COMPLETED
        end_reason = (session.session_state or {}).get("end_reason")
        if session.status == "COMPLETED" and not end_reason:
            session.status = "IN_PROGRESS"
            session.completed_at = None
            db.commit()
            db.refresh(session)

        # 1. Retrieve all questions and answers for this session
        questions = (
            db.query(InterviewQuestion)
            .filter(InterviewQuestion.session_id == session_id)
            .order_by(InterviewQuestion.created_at.asc())
            .all()
        )
        answers = (
            db.query(InterviewAnswer)
            .filter(InterviewAnswer.session_id == session_id)
            .all()
        )

        # 2. Group answers by question_id
        answers_by_question: Dict[UUID, List[InterviewAnswer]] = defaultdict(list)
        for ans in answers:
            answers_by_question[ans.question_id].append(ans)

        # 3. Build AskedQuestionState list & identify latest attempts
        asked_questions: List[AskedQuestionState] = []
        latest_evaluated_answers: Dict[UUID, InterviewAnswer] = {}
        knowledge_gaps: List[KnowledgeGapItem] = []

        tested_skills_set: Set[str] = set()
        tested_tech_set: Set[str] = set()
        tested_rel_set: Set[str] = set()
        tested_claim_set: Set[str] = set()
        tested_proj_set: Set[str] = set()

        for q in questions:
            # Track tested topics from question metadata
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

            q_answers = answers_by_question.get(q.id, [])
            attempt_count = len(q_answers)
            status = "UNANSWERED"
            latest_score = None
            latest_feedback = None

            if q_answers:
                sorted_ans = sorted(
                    q_answers,
                    key=lambda a: (
                        getattr(a, "attempt_number", 0) or 0,
                        a.created_at or datetime.min,
                        str(a.id)
                    ),
                    reverse=True
                )
                latest_ans = sorted_ans[0]
                status = latest_ans.status
                latest_score = latest_ans.overall_score
                latest_feedback = latest_ans.evaluation_feedback

                if latest_ans.status == "EVALUATED":
                    latest_evaluated_answers[q.id] = latest_ans

                    # Accumulate knowledge gaps
                    missing = list(latest_ans.missing_concepts or [])
                    weaknesses = list(latest_ans.weaknesses or [])
                    score = latest_ans.overall_score or 0.0

                    if score < 50.0:
                        severity = "HIGH"
                    elif score < 75.0:
                        severity = "MEDIUM"
                    else:
                        severity = "LOW"

                    NON_SUBSTANTIVE_CONCEPTS = {
                        "none", "none significant", "n/a", "na", "no major omissions",
                        "nothing substantive", "none noted", "nil", "nothing", "no missing concepts",
                        "not applicable", "no critical omissions", "no significant omissions",
                        "no omissions", "no major gaps", "none observed"
                    }
                    substantive_missing = [
                        c for c in missing
                        if isinstance(c, str)
                        and c.strip().lower() not in NON_SUBSTANTIVE_CONCEPTS
                        and not any(c.strip().lower().startswith(p) for p in ["none ", "none.", "no major", "no significant", "no critical", "nothing "])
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
                                score=score
                            )
                        )

            asked_questions.append(
                AskedQuestionState(
                    question_id=q.id,
                    question_text=q.question_text,
                    category=q.category,
                    difficulty=q.difficulty,
                    target_project=q.target_project,
                    target_entity=q.target_entity,
                    target_relationship=q.target_relationship,
                    targeted_claim=q.targeted_claim,
                    expected_concepts=list(q.expected_concepts or []),
                    status=status,
                    attempt_count=attempt_count,
                    latest_score=latest_score,
                    latest_feedback_summary=latest_feedback,
                    is_follow_up=bool(q.parent_question_id),
                    parent_question_id=q.parent_question_id,
                    asked_at=q.created_at,
                    # Project identifier for project-based questions
                    project_identifier=self._get_project_identifier(q.target_project, db, session.resume_id) if q.target_project else None,
                )
            )

        # 4. Progress calculations
        total_q = len(questions)
        completed_q = len(latest_evaluated_answers)
        progress_pct = round((completed_q / total_q) * 100, 1) if total_q > 0 else 0.0

        now_utc = datetime.now(timezone.utc)
        duration_sec = None
        if session.started_at:
            end_t = session.completed_at or now_utc
            try:
                # Handle timezone-aware / naive calculations safely
                start_t = session.started_at if session.started_at.tzinfo else session.started_at.replace(tzinfo=timezone.utc)
                end_t = end_t if end_t.tzinfo else end_t.replace(tzinfo=timezone.utc)
                duration_sec = max(0.0, round((end_t - start_t).total_seconds(), 1))
            except Exception:
                duration_sec = None

        progress = InterviewProgressState(
            completed_questions=completed_q,
            total_questions=total_q,
            progress_percentage=progress_pct,
            overall_score=session.overall_score,
            category_scores=dict(session.category_scores or {}),
            status=session.status,
            duration_seconds=duration_sec,
        )

        # 5. Synchronize state to session_state JSON in PostgreSQL
        state_dict = dict(session.session_state or {})
        state_dict["tested_skills"] = sorted(list(tested_skills_set))
        state_dict["tested_technologies"] = sorted(list(tested_tech_set))
        state_dict["tested_relationships"] = sorted(list(tested_rel_set))
        state_dict["tested_claims"] = sorted(list(tested_claim_set))
        state_dict["tested_projects"] = sorted(list(tested_proj_set))
        state_dict["knowledge_gaps"] = [g.model_dump(mode="json") for g in knowledge_gaps]
        session.session_state = state_dict

        # Keep session counters aligned
        session.total_questions = total_q
        session.completed_questions = completed_q

        db.commit()
        db.refresh(session)

        # Include question plan from session_state
        question_plan = state_dict.get("question_plan", [])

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
            knowledge_state=state_dict.get("knowledge_state"),
            session_metadata=state_dict.get("metadata", {}),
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
        """Simple question selection without per-question adaptation."""
        from app.services.question_bank_service import question_bank_service
        from app.schemas.question_bank import QuestionBankSelectionRequest
        from app.schemas.adaptive_selection import AdaptiveNextQuestionResponse, NextQuestionSelectionResult, AdaptiveStrategyType
        from app.models.interview import InterviewSession, InterviewQuestion
        from uuid import UUID as UUIDType, uuid4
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
        
        # Find the next unanswered question in the plan
        questions = self.get_session_questions(session_id, db)
        answered_count = len(questions)
        
        if answered_count >= len(plan):
            return AdaptiveNextQuestionResponse(
                session_id=session_id,
                resume_id=session.resume_id,
                status="BUDGET_EXHAUSTED",
                message="All questions answered"
            )
        
        next_plan_item = plan[answered_count]
        
        if next_plan_item["question_type"] == "skills":
            # Select from question bank with fallback logic
            target_skill = next_plan_item.get("target_entity")
            target_difficulty = next_plan_item.get("difficulty", 3)
            
            # Get already selected question bank question IDs to avoid duplicates
            selected_questions = [q for q in questions if q.source == "bank" and q.source_question_id]
            
            # Use the fallback selection method
            q = self._select_question_for_skill_slot(
                db=db,
                target_skill=target_skill,
                target_difficulty=target_difficulty,
                selected_questions=selected_questions,
                candidate_id=session.user_id
            )
            
            if q:
                # Create InterviewQuestion from question bank question
                interview_q = InterviewQuestion(
                    id=uuid4(),
                    session_id=session_id,
                    resume_id=session.resume_id,
                    question_text=q.question,
                    difficulty=q.difficulty_level,
                    category=q.topic,
                    question_type="skills",
                    target_entity=q.skill,
                    source="bank",
                    source_question_id=q.id,
                    slot_status="READY",
                    slot_position=answered_count + 1,
                    evidence_ids=q.expected_concepts or [],
                    expected_concepts=q.expected_concepts or [],
                    rationale="Selected from question bank",
                    created_at=datetime.now(timezone.utc)
                )
                db.add(interview_q)
                db.commit()
                db.refresh(interview_q)
                
                selection = NextQuestionSelectionResult(
                    strategy=AdaptiveStrategyType.UNCOVERED_TOPIC,
                    target_topic=q.skill,
                    target_entity=q.skill,
                    target_project=None,
                    target_claim_id=None,
                    target_relationship=None,
                    category=q.topic,
                    difficulty=q.difficulty_level,
                    rationale=f"Selected from question bank for skill {q.skill}",
                    is_follow_up=False,
                    parent_question_id=None,
                    consecutive_followup_count=0,
                )
                
                return AdaptiveNextQuestionResponse(
                    session_id=session_id,
                    resume_id=session.resume_id,
                    status="GENERATED",
                    selection=selection,
                    question_id=interview_q.id,
                    question_text=interview_q.question_text,
                    category=interview_q.category,
                    difficulty=interview_q.difficulty,
                    target_project=interview_q.target_project,
                    target_entity=interview_q.target_entity,
                    evidence_ids=interview_q.evidence_ids or [],
                    expected_concepts=interview_q.expected_concepts or [],
                    evidence_text=None,
                    grounding_score=None,
                    assessed_difficulty=interview_q.difficulty,
                    difficulty_rationale=interview_q.rationale,
                    rubric_version="v2.0-canonical-5level",
                    grounding_status="PASSED",
                )
            
            # If no question found even with fallbacks, return error (should not happen with fallbacks)
            logger.error(f"Failed to find any question for skill={target_skill}, difficulty={target_difficulty}")
            return AdaptiveNextQuestionResponse(
                session_id=session_id,
                resume_id=session.resume_id,
                status="ERROR",
                message=f"No questions available for {target_skill} at difficulty {target_difficulty}"
            )
        
        # For project questions
        return AdaptiveNextQuestionResponse(
            session_id=session_id,
            resume_id=session.resume_id,
            status="PENDING_GENERATION",
            message="Project question will be generated in background"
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
        from app.services.question_bank_service import question_bank_service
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


