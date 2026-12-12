import json
import logging
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Dict, Any, Optional, Set
from uuid import UUID

import yaml
from fastapi import HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import func, or_, case as sa_case

from app.models.question_bank import QuestionBankQuestion, QuestionBankImportLog, CandidateQuestionHistory, QuestionUsageHistory, SkillCoverage
from app.models.user import User
from app.schemas.question_bank import (
    QuestionBankQuestionCreate,
    QuestionBankQuestionUpdate,
    QuestionBankQuestionResponse,
    QuestionBankImportRequest,
    QuestionBankImportResponse,
    QuestionBankCoverageReport,
    QuestionBankCoverageSummary,
    QuestionBankSelectionRequest,
    QuestionBankSelectionResult,
    CandidateQuestionHistoryResponse,
    QuestionSlotResult,
    SlotStatus,
)
from app.core.config import settings

logger = logging.getLogger(__name__)

# Config-driven threshold for coverage report (default 5 per level)
MIN_QUESTIONS_PER_SKILL_DIFFICULTY = settings.QUESTION_BANK_MIN_QUESTIONS_PER_LEVEL

# Path to skill aliases data file
SKILL_ALIASES_PATH = Path(__file__).parent.parent / "resources" / "skill_aliases.yaml"


class QuestionBankService:
    """Manages the centralized Technical Skills Question Bank."""

    def __init__(self):
        self._skill_aliases = self._load_skill_aliases()

    def _load_skill_aliases(self) -> Dict[str, str]:
        """Load skill aliases from YAML data file.
        
        Raises:
            FileNotFoundError: If the skill aliases file is not found.
            yaml.YAMLError: If the YAML file is malformed.
            ValueError: If the YAML structure is invalid (missing 'skill_aliases' key).
        """
        if not SKILL_ALIASES_PATH.exists():
            raise FileNotFoundError(f"Skill aliases file not found at {SKILL_ALIASES_PATH}")
        
        try:
            with open(SKILL_ALIASES_PATH, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f)
        except yaml.YAMLError as e:
            raise yaml.YAMLError(f"Failed to parse skill aliases YAML at {SKILL_ALIASES_PATH}: {e}")
        
        if not isinstance(data, dict):
            raise ValueError(f"Skill aliases YAML must be a dictionary, got {type(data).__name__}")
        
        skill_aliases = data.get('skill_aliases')
        if skill_aliases is None:
            raise ValueError(f"Skill aliases YAML missing required 'skill_aliases' key at {SKILL_ALIASES_PATH}")
        
        if not isinstance(skill_aliases, dict):
            raise ValueError(f"'skill_aliases' must be a dictionary, got {type(skill_aliases).__name__}")
        
        aliases = {}
        for canonical, aliases_list in skill_aliases.items():
            if not isinstance(aliases_list, list):
                raise ValueError(f"Aliases for '{canonical}' must be a list, got {type(aliases_list).__name__}")
            for alias in aliases_list:
                if not isinstance(alias, str):
                    raise ValueError(f"Alias must be a string, got {type(alias).__name__} in '{canonical}'")
                aliases[alias.lower()] = canonical
        return aliases

    def normalize_skill(self, skill: str) -> str:
        """Normalize a skill name to its canonical form.
        
        Matching is case-insensitive. Unknown skills fall through (returned as-is).
        Single-letter skills (C, R, Go) are protected by the alias definitions
        which use space-padded tokens for whole-token matching.
        """
        return self._skill_aliases.get(skill.lower(), skill)

    def create_question(self, db: Session, data: QuestionBankQuestionCreate) -> QuestionBankQuestionResponse:
        """Create a new question bank entry."""
        # Check for duplicate question_id
        existing = db.query(QuestionBankQuestion).filter(
            QuestionBankQuestion.question_id == data.question_id
        ).first()
        if existing:
            raise HTTPException(status_code=409, detail=f"Question ID '{data.question_id}' already exists.")

        question = QuestionBankQuestion(
            question_id=data.question_id,
            skill=data.skill,
            topic=data.topic,
            difficulty_level=data.difficulty_level,
            question_type=data.question_type,
            question=data.question,
            expected_concepts=data.expected_concepts,
            evaluation_rubric=data.evaluation_rubric,
            is_active=data.is_active,
            source=data.source,
            author=data.author,
        )
        db.add(question)
        db.commit()
        db.refresh(question)
        
        # Automatically refresh skill coverage after creation
        self.refresh_skill_coverage(db)
        return QuestionBankQuestionResponse.model_validate(question)

    def bulk_import_from_json(self, db: Session, request: QuestionBankImportRequest) -> QuestionBankImportResponse:
        """Import questions from a JSON file."""
        import_log = QuestionBankImportLog(
            source_file=request.source_file,
            status="PENDING",
        )
        db.add(import_log)
        db.commit()

        try:
            with open(request.source_file, 'r', encoding='utf-8') as f:
                data = json.load(f)

            questions_data = data.get("questions", []) if isinstance(data, dict) else data
            import_log.total_questions = len(questions_data)

            imported = 0
            skipped = 0
            errors = []

            for idx, q_data in enumerate(questions_data):
                try:
                    # Import validation (Phase F requirement)
                    validation_errors, validation_warnings = self._validate_question_data(q_data, idx)
                    if validation_errors:
                        for err in validation_errors:
                            errors.append({"index": idx, "error": err, "data": q_data})
                        import_log.error_count += len(validation_errors)
                        continue
                    
                    # Determine review_status: pending if there are warnings, draft otherwise
                    review_status = "pending" if validation_warnings else "draft"

                    # Normalize skill name
                    canonical_skill = self.normalize_skill(q_data.get("skill", ""))

                    # Check for existing
                    existing = db.query(QuestionBankQuestion).filter(
                        QuestionBankQuestion.question_id == q_data.get("question_id")
                    ).first()

                    if existing:
                        if request.overwrite_existing:
                            # Update existing
                            existing.skill = canonical_skill
                            existing.topic = q_data.get("topic", "")
                            existing.difficulty_level = q_data.get("difficulty_level", 3)
                            existing.question_type = q_data.get("question_type", "Conceptual")
                            existing.question = q_data.get("question", "")
                            existing.expected_concepts = q_data.get("expected_concepts", [])
                            existing.evaluation_rubric = q_data.get("evaluation_rubric")
                            existing.is_active = q_data.get("is_active", True)
                            existing.source = q_data.get("source", "import")
                            existing.author = q_data.get("author")
                            existing.version += 1
                            existing.updated_at = datetime.now(timezone.utc)
                            existing.review_status = review_status
                            imported += 1
                        else:
                            skipped += 1
                    else:
                        question = QuestionBankQuestion(
                            question_id=q_data.get("question_id", f"IMPORT_{uuid.uuid4().hex[:8]}"),
                            skill=canonical_skill,
                            topic=q_data.get("topic", ""),
                            difficulty_level=q_data.get("difficulty_level", 3),
                            question_type=q_data.get("question_type", "Conceptual"),
                            question=q_data.get("question", ""),
                            expected_concepts=q_data.get("expected_concepts", []),
                            evaluation_rubric=q_data.get("evaluation_rubric"),
                            is_active=q_data.get("is_active", True),
                            source=q_data.get("source", "import"),
                            author=q_data.get("author"),
                            review_status=review_status,
                        )
                        db.add(question)
                        imported += 1
                    
                    # Log warnings if any
                    if validation_warnings:
                        for warn in validation_warnings:
                            errors.append({"index": idx, "warning": warn, "data": q_data})

                except Exception as e:
                    errors.append({"index": idx, "error": str(e), "data": q_data})
                    import_log.error_count += 1

            import_log.imported_count = imported
            import_log.skipped_count = skipped
            import_log.errors = errors if errors else None
            import_log.status = "COMPLETED"
            import_log.completed_at = datetime.now(timezone.utc)
            db.commit()

            # Automatically refresh skill coverage after import
            self.refresh_skill_coverage(db)

            return QuestionBankImportResponse(
                import_log_id=import_log.id,
                total_questions=import_log.total_questions,
                imported_count=imported,
                skipped_count=skipped,
                error_count=import_log.error_count,
                status=import_log.status,
                message=f"Imported {imported}, skipped {skipped}, errors {import_log.error_count}"
            )

        except Exception as e:
            import_log.status = "FAILED"
            import_log.errors = [{"error": str(e)}]
            import_log.completed_at = datetime.now(timezone.utc)
            db.commit()
            raise HTTPException(status_code=500, detail=f"Import failed: {str(e)}")

    def _validate_question_data(self, q_data: dict, idx: int) -> tuple[List[str], List[str]]:
        """Validate question data during import. Returns tuple of (errors, warnings).
        Errors cause rejection; warnings are logged but question is imported with review_status=pending.
        """
        errors = []
        warnings = []
        
        # Check required fields
        required_fields = ["question_id", "skill", "topic", "difficulty_level", "question_type", "question"]
        for field in required_fields:
            if not q_data.get(field):
                errors.append(f"Missing required field: {field}")
        
        # Validate difficulty level
        diff = q_data.get("difficulty_level")
        if diff is not None and (not isinstance(diff, int) or diff < 1 or diff > 5):
            errors.append(f"difficulty_level must be integer 1-5, got: {diff}")
        
        # Validate question text: must have at least one question mark or sentence ending
        question_text = q_data.get("question", "")
        if question_text:
            question_marks = question_text.count("?")
            sentence_endings = question_text.count(".") + question_text.count("!") + question_text.count("?")
            # Must have at least one question mark or sentence ending
            if question_marks == 0 and sentence_endings == 0:
                errors.append("Question text must end with a question mark or period/exclamation")
        
        # Validate question_type
        valid_types = ["Conceptual", "Implementation", "Architecture", "Debugging", "Scenario-Based", "Trade-Offs", "Security", "Performance", "Fundamentals", "Advanced Depth"]
        q_type = q_data.get("question_type")
        if q_type and q_type not in valid_types:
            errors.append(f"Unknown question_type: {q_type}. Valid types: {valid_types}")
        
        # Multi-part question lint: warn if question contains multiple question marks
        if question_text:
            question_marks = question_text.count("?")
            if question_marks > 1:
                warnings.append(f"Multi-part question detected ({question_marks} question marks); will be imported with review_status=pending")
        
        # Check non-empty expected_concepts if provided
        expected = q_data.get("expected_concepts")
        if expected is not None and (not isinstance(expected, list) or len(expected) == 0):
            errors.append("expected_concepts must be a non-empty list if provided")
        
        return errors, warnings

    def get_coverage_report(self, db: Session, resume_id: Optional[UUID] = None) -> QuestionBankCoverageSummary:
        """Generate completeness report for the question bank."""
        # Get all active questions grouped by skill and difficulty
        questions = db.query(QuestionBankQuestion).filter(
            QuestionBankQuestion.is_active == True
        ).all()

        skill_stats: Dict[str, Dict[int, List[QuestionBankQuestion]]] = defaultdict(lambda: defaultdict(list))
        for q in questions:
            skill_stats[q.skill][q.difficulty_level].append(q)

        supported_skills = sorted(skill_stats.keys())
        skill_reports = []
        incomplete_skills = []
        resume_skill_coverage = {}

        for skill in supported_skills:
            by_difficulty = {}
            topics_covered = set()
            is_complete = True
            missing_difficulties = []

            for diff in range(1, 6):
                questions_at_diff = skill_stats[skill].get(diff, [])
                by_difficulty[diff] = len(questions_at_diff)
                for q in questions_at_diff:
                    topics_covered.add(q.topic)

                if len(questions_at_diff) < MIN_QUESTIONS_PER_SKILL_DIFFICULTY:
                    is_complete = False
                    missing_difficulties.append(diff)

            if not is_complete:
                incomplete_skills.append(skill)

            skill_reports.append(QuestionBankCoverageReport(
                skill=skill,
                total_questions=sum(by_difficulty.values()),
                by_difficulty=by_difficulty,
                topics_covered=sorted(topics_covered),
                is_complete=is_complete,
                missing_difficulties=missing_difficulties,
            ))
            
            # Build resume skill coverage if resume_id provided
            if resume_id:
                # This would be populated by the caller with resume-specific data
                pass

        overall_complete = len(incomplete_skills) == 0

        return QuestionBankCoverageSummary(
            supported_skills=supported_skills,
            total_questions=len(questions),
            skill_reports=skill_reports,
            overall_complete=overall_complete,
            incomplete_skills=incomplete_skills,
            threshold_per_level=MIN_QUESTIONS_PER_SKILL_DIFFICULTY,
            resume_skill_coverage=resume_skill_coverage if resume_skill_coverage else None,
        )

    def select_questions_for_candidate(
        self,
        db: Session,
        request: QuestionBankSelectionRequest
    ) -> QuestionBankSelectionResult:
        """
        Select questions for the Skills phase with per-slot status reporting.

        Returns a structured result with per-slot status. Never raises 404.
        Fallback logic: (a) another covered skill, (b) adjacent difficulty, (c) report missing.
        History is recorded when question is shown (not at selection time).
        """
        # Normalize candidate skills (preserving resume order)
        normalized_skills = [self.normalize_skill(s) for s in request.candidate_skills]

        # Get candidate's history to avoid repetition
        excluded_ids = set()
        if request.candidate_id:
            history = db.query(CandidateQuestionHistory).filter(
                CandidateQuestionHistory.candidate_id == request.candidate_id
            ).all()
            excluded_ids = {h.question_bank_question_id for h in history}

        if request.exclude_question_ids:
            excluded_ids.update(request.exclude_question_ids)

        # Prepare difficulties per slot
        difficulties = request.difficulties
        if len(difficulties) < request.count:
            # Pad with last difficulty if fewer provided than count
            difficulties = difficulties + [difficulties[-1]] * (request.count - len(difficulties))
        difficulties = difficulties[:request.count]

        # Determine skill priority order (resume order by default)
        if request.prefer_resume_order:
            skill_priority = normalized_skills
        else:
            # Fallback: skills with fewer total questions in bank (for coverage)
            skill_counts = db.query(
                QuestionBankQuestion.skill,
                func.count(QuestionBankQuestion.id)
            ).filter(
                QuestionBankQuestion.is_active == True
            ).group_by(QuestionBankQuestion.skill).all()
            skill_count_map = {s: c for s, c in skill_counts}
            skill_priority = sorted(
                [s for s in normalized_skills if s in skill_count_map],
                key=lambda s: skill_count_map.get(s, 0)
            )

        slots = []
        selected = []
        selected_skill_topics = set()
        total_missing_skill = 0
        total_missing_level = 0
        total_fallback_used = 0

        for slot_index, target_difficulty in enumerate(difficulties):
            # Determine target skill for this slot (cycle through skills in priority order)
            target_skill = skill_priority[slot_index % len(skill_priority)] if skill_priority else None
            
            slot_result = self._fill_slot(
                db=db,
                slot_index=slot_index,
                target_skill=target_skill,
                target_difficulty=target_difficulty,
                normalized_skills=normalized_skills,
                excluded_ids=excluded_ids,
                selected=selected,
                selected_topics=set(),
                request=request,
                fallback_to_adjacent=request.fallback_to_adjacent_levels,
                max_level_delta=request.max_level_delta,
            )
            
            slots.append(slot_result)
            
            if slot_result.question:
                selected.append(slot_result.question)
                if slot_result.question and hasattr(slot_result.question, 'skill') and hasattr(slot_result.question, 'topic'):
                    selected_skill_topics.add(f"{slot_result.question.skill}:{slot_result.question.topic}")

            # Update counters
            if slot_result.status == "filled":
                pass
            elif slot_result.status == "missing_skill":
                total_missing_skill += 1
            elif slot_result.status == "missing_level":
                total_missing_level += 1
            elif slot_result.status == "fallback_used":
                total_fallback_used += 1

        # Calculate diversity score
        unique_topics = len(set(q.topic for q in selected))
        unique_skills = len(set(q.skill for q in selected))
        diversity_score = (unique_topics + unique_skills) / (2 * len(selected)) if selected else 0.0

        # Build notes
        notes = []
        if total_missing_skill > 0:
            notes.append(f"{total_missing_skill} slot(s) missing: skill not in question bank")
        if total_missing_level > 0:
            notes.append(f"{total_missing_level} slot(s) missing: no questions at target difficulty")
        if total_fallback_used > 0:
            notes.append(f"{total_fallback_used} slot(s) filled via fallback")

        return QuestionBankSelectionResult(
            slots=slots,
            total_requested=request.count,
            total_filled=len(selected),
            total_missing_skill=total_missing_skill,
            total_missing_level=total_missing_level,
            total_fallback_used=total_fallback_used,
            diversity_score=diversity_score,
            notes=notes,
        )

    def _fill_slot(
        self,
        db: Session,
        slot_index: int,
        target_skill: Optional[str],
        target_difficulty: int,
        normalized_skills: List[str],
        excluded_ids: set,
        selected: List,
        selected_topics: set,
        request,
        fallback_to_adjacent: bool,
        max_level_delta: int,
    ):
        """Fill a single slot with the best available question."""
        from app.schemas.question_bank import QuestionSlotResult, SlotStatus
        
        # Try exact match first
        if target_skill:
            questions = db.query(QuestionBankQuestion).filter(
                QuestionBankQuestion.skill == target_skill,
                QuestionBankQuestion.difficulty_level == target_difficulty,
                QuestionBankQuestion.is_active == True,
                QuestionBankQuestion.id.notin_(excluded_ids) if excluded_ids else True
            ).all()
            
            if questions:
                # Sort by topic diversity (prefer topics not yet selected)
                selected_topics = {q.topic for q in selected if hasattr(q, 'topic')}
                questions.sort(key=lambda q: (q.topic in {qt.topic for qt in selected if hasattr(qt, 'topic')}, q.topic))
                
                for q in questions:
                    return QuestionSlotResult(
                        slot_index=slot_index,
                        target_difficulty=target_difficulty,
                        target_skill=target_skill,
                        status=SlotStatus.FILLED,
                        question=QuestionBankQuestionResponse.model_validate(q),
                    )

        # Fallback 1: Try other covered skills at same difficulty
        if fallback_to_adjacent:
            for skill in normalized_skills:
                if skill == target_skill:
                    continue
                questions = db.query(QuestionBankQuestion).filter(
                    QuestionBankQuestion.skill == skill,
                    QuestionBankQuestion.difficulty_level == target_difficulty,
                    QuestionBankQuestion.is_active == True,
                    QuestionBankQuestion.id.notin_(excluded_ids) if excluded_ids else True
                ).all()
                
                if questions:
                    selected_topics = {q.topic for q in selected if hasattr(q, 'topic')}
                    questions.sort(key=lambda q: (q.topic in selected_topics, q.topic))
                    
                    for q in questions:
                        return QuestionSlotResult(
                            slot_index=slot_index,
                            target_difficulty=target_difficulty,
                            target_skill=target_skill,
                            status=SlotStatus.FALLBACK_USED,
                            reason=f"Skill '{target_skill}' not available at level {target_difficulty}; used '{skill}' instead",
                            question=QuestionBankQuestionResponse.model_validate(q),
                            fallback_details={"fallback_type": "skill_substitution", "original_skill": target_skill, "used_skill": skill},
                        )

        # Fallback 2: Try adjacent difficulty levels for same skill
        if fallback_to_adjacent and target_skill:
            for delta in range(1, 3):  # max 2 levels up/down
                for direction in [-1, 1]:
                    adj_difficulty = target_difficulty + (delta * direction)
                    if 1 <= adj_difficulty <= 5:
                        questions = db.query(QuestionBankQuestion).filter(
                            QuestionBankQuestion.skill == target_skill,
                            QuestionBankQuestion.difficulty_level == adj_difficulty,
                            QuestionBankQuestion.is_active == True,
                            QuestionBankQuestion.id.notin_(excluded_ids) if excluded_ids else True
                        ).all()
                        
                        if questions:
                            selected_topics = {q.topic for q in selected if hasattr(q, 'topic')}
                            questions.sort(key=lambda q: (q.topic in {qt.topic for qt in selected if hasattr(qt, 'topic')}, q.topic))
                            
                            for q in questions:
                                return QuestionSlotResult(
                                    slot_index=slot_index,
                                    target_difficulty=target_difficulty,
                                    target_skill=target_skill,
                                    status=SlotStatus.FALLBACK_USED,
                                    reason=f"No questions at level {target_difficulty} for '{target_skill}'; using level {adj_difficulty}",
                                    question=QuestionBankQuestionResponse.model_validate(q),
                                    fallback_details={
                                        "fallback_type": "level_adjustment",
                                        "original_difficulty": target_difficulty,
                                        "used_difficulty": adj_difficulty,
                                    },
                                )

        # No question found
        reason = "Skill not in question bank" if target_skill and target_skill not in normalized_skills else f"No questions at difficulty {target_difficulty} for skill '{target_skill}'"
        status = SlotStatus.MISSING_SKILL if target_skill and target_skill not in normalized_skills else SlotStatus.MISSING_LEVEL
        
        return QuestionSlotResult(
            slot_index=slot_index,
            target_difficulty=target_difficulty,
            target_skill=target_skill,
            status=status,
            reason=reason,
        )

    def get_question(self, db: Session, question_id: UUID) -> QuestionBankQuestionResponse:
        """Get a single question by ID."""
        question = db.query(QuestionBankQuestion).filter(
            QuestionBankQuestion.id == question_id
        ).first()
        if not question:
            raise HTTPException(status_code=404, detail="Question not found")
        return QuestionBankQuestionResponse.model_validate(question)

    def list_questions(
        self,
        db: Session,
        skill: Optional[str] = None,
        difficulty: Optional[int] = None,
        is_active: Optional[bool] = None,
        limit: int = 100,
        offset: int = 0
    ) -> List[QuestionBankQuestionResponse]:
        """List questions with filters."""
        query = db.query(QuestionBankQuestion)
        if skill:
            query = query.filter(QuestionBankQuestion.skill == skill)
        if difficulty:
            query = query.filter(QuestionBankQuestion.difficulty_level == difficulty)
        if is_active is not None:
            query = query.filter(QuestionBankQuestion.is_active == is_active)
        questions = query.order_by(QuestionBankQuestion.skill, QuestionBankQuestion.difficulty_level).offset(offset).limit(limit).all()
        return [QuestionBankQuestionResponse.model_validate(q) for q in questions]

    def update_question(self, db: Session, question_id: UUID, data: QuestionBankQuestionUpdate) -> QuestionBankQuestionResponse:
        """Update a question bank entry."""
        question = db.query(QuestionBankQuestion).filter(
            QuestionBankQuestion.id == question_id
        ).first()
        if not question:
            raise HTTPException(status_code=404, detail="Question not found")

        update_data = data.model_dump(exclude_unset=True)
        for field, value in update_data.items():
            setattr(question, field, value)
        question.version += 1
        question.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(question)
        
        # Automatically refresh skill coverage after update
        self.refresh_skill_coverage(db)
        return QuestionBankQuestionResponse.model_validate(question)

    def deactivate_question(self, db: Session, question_id: UUID) -> QuestionBankQuestionResponse:
        """Soft delete a question."""
        result = self.update_question(db, question_id, QuestionBankQuestionUpdate(is_active=False))
        # refresh_skill_coverage already called by update_question
        return result

    def record_question_shown(
        self,
        db: Session,
        candidate_id: UUID,
        question_bank_question_id: UUID,
        session_id: UUID,
    ) -> bool:
        """
        Record that a question was shown to a candidate.
        Idempotent: safe to call multiple times (e.g., on preview/refresh).
        Returns True if newly recorded, False if already existed.
        """
        existing = db.query(CandidateQuestionHistory).filter(
            CandidateQuestionHistory.candidate_id == candidate_id,
            CandidateQuestionHistory.question_bank_question_id == question_bank_question_id,
            CandidateQuestionHistory.session_id == session_id,
        ).first()
        
        if existing:
            return False
        
        history = CandidateQuestionHistory(
            candidate_id=candidate_id,
            question_bank_question_id=question_bank_question_id,
            session_id=session_id,
            was_evaluated=False,
        )
        db.add(history)
        db.commit()
        return True

    def record_question_usage(
        self,
        db: Session,
        question_id: UUID,
        session_id: UUID,
        candidate_id: UUID,
        session_type: str = "interview",
    ) -> bool:
        """
        Record that a question was actually served to a user (delivered for answering).
        This increments usage_count, creates QuestionUsageHistory, records CandidateQuestionHistory,
        and updates skill_coverage. All within a single transaction.
        Idempotent: safe to call multiple times for the same candidate/question/session combination.
        Returns True if newly recorded, False if already recorded for this candidate/question/session combo.
        """
        from app.models.question_bank import QuestionUsageHistory, SkillCoverage, CandidateQuestionHistory
        
        # Check if already recorded for this candidate/question/session combination
        # Use CandidateQuestionHistory which has the proper unique constraint on 
        # (candidate_id, question_bank_question_id, session_id)
        existing_history = db.query(CandidateQuestionHistory).filter(
            CandidateQuestionHistory.candidate_id == candidate_id,
            CandidateQuestionHistory.question_bank_question_id == question_id,
            CandidateQuestionHistory.session_id == session_id,
        ).first()
        
        if existing_history:
            return False
        
        # Get the question to update its usage count and get skill/topic/difficulty
        question = db.query(QuestionBankQuestion).filter(
            QuestionBankQuestion.id == question_id
        ).first()
        
        if not question:
            return False
        
        # Increment usage count
        question.usage_count = (question.usage_count or 0) + 1
        question.last_used_at = datetime.now(timezone.utc)
        
        # Update usage_by_session (JSON array of session IDs)
        usage_sessions = question.usage_by_session or []
        if str(session_id) not in usage_sessions:
            usage_sessions.append(str(session_id))
        question.usage_by_session = usage_sessions
        
        # Create QuestionUsageHistory record (for analytics - one per delivery)
        usage_history = QuestionUsageHistory(
            question_id=question_id,
            session_id=session_id,
            skill=question.coverage_skill or question.skill,
            topic=question.coverage_topic or question.topic,
            difficulty_level=question.coverage_difficulty or question.difficulty_level,
            session_type="interview",
            was_evaluated=False,
        )
        db.add(usage_history)
        
        # Create CandidateQuestionHistory record (for idempotency enforcement)
        candidate_history = CandidateQuestionHistory(
            candidate_id=candidate_id,
            question_bank_question_id=question_id,
            session_id=session_id,
            asked_at=datetime.now(timezone.utc),
            was_evaluated=False,
        )
        db.add(candidate_history)
        
        # Update skill_coverage table
        skill = question.coverage_skill or question.skill
        topic = question.coverage_topic or question.topic
        difficulty = question.coverage_difficulty or question.difficulty_level
        
        if skill and difficulty is not None:
            coverage = db.query(SkillCoverage).filter(
                SkillCoverage.skill == skill,
                SkillCoverage.topic == topic,
                SkillCoverage.difficulty_level == difficulty
            ).first()
            
            if not coverage:
                coverage = SkillCoverage(
                    skill=skill,
                    topic=topic,
                    difficulty_level=difficulty,
                    total_questions=0,
                    active_questions=0,
                    used_questions=0,
                    min_required=5,
                )
                db.add(coverage)
                db.flush()
            
            # Increment used_questions count
            coverage.used_questions = (coverage.used_questions or 0) + 1
            coverage.updated_at = datetime.now(timezone.utc)
        
        db.commit()
        return True

    def refresh_skill_coverage(self, db: Session) -> None:
        """
        Recalculate skill_coverage table from current question bank data.
        Should be run after bulk imports or periodically.
        Idempotent: can be safely run multiple times.
        """
        from app.models.question_bank import SkillCoverage
        
        # Get all questions grouped by skill/topic/difficulty
        # Total count includes all questions, active_count only active ones
        from sqlalchemy import func
        stats = db.query(
            QuestionBankQuestion.skill,
            QuestionBankQuestion.topic,
            QuestionBankQuestion.difficulty_level,
            func.count(QuestionBankQuestion.id).label('total_count'),
            func.sum(sa_case((QuestionBankQuestion.is_active == True, 1), else_=0)).label('active_count'),
            func.sum(sa_case((QuestionBankQuestion.usage_count > 0, 1), else_=0)).label('used_count'),
            func.avg(QuestionBankQuestion.quality_score).label('avg_quality'),
        ).group_by(
            QuestionBankQuestion.skill,
            QuestionBankQuestion.topic,
            QuestionBankQuestion.difficulty_level
        ).all()
        
        # Track which combinations exist in the current bank
        current_combinations = set()
        
        for stat in stats:
            skill, topic, diff, total, active, used, avg_quality = stat
            current_combinations.add((skill, topic or "", diff))
            
            coverage = db.query(SkillCoverage).filter(
                SkillCoverage.skill == skill,
                SkillCoverage.topic == topic,
                SkillCoverage.difficulty_level == diff
            ).first()
            
            if not coverage:
                coverage = SkillCoverage(
                    skill=skill,
                    topic=topic,
                    difficulty_level=diff,
                    min_required=5,
                )
                db.add(coverage)
            
            coverage.total_questions = total
            coverage.active_questions = active
            coverage.used_questions = used or 0
            coverage.avg_quality_score = int(avg_quality) if avg_quality else None
            coverage.is_sufficient = (active or 0) >= 5  # Default min_required is 5
            coverage.updated_at = datetime.now(timezone.utc)
        
        # Optionally: mark as insufficient any coverage rows that no longer have questions
        # (We don't delete them to preserve history)
        all_coverage = db.query(SkillCoverage).all()
        for coverage in all_coverage:
            key = (coverage.skill, coverage.topic or "", coverage.difficulty_level)
            if key not in current_combinations:
                coverage.active_questions = 0
                coverage.is_sufficient = False
                coverage.updated_at = datetime.now(timezone.utc)
        
        db.commit()

    def get_coverage_report(self, db: Session, resume_id: Optional[UUID] = None) -> QuestionBankCoverageSummary:
        """Generate completeness report for the question bank."""
        # Get all active questions grouped by skill and difficulty
        questions = db.query(QuestionBankQuestion).filter(
            QuestionBankQuestion.is_active == True
        ).all()

        skill_stats: Dict[str, Dict[int, List[QuestionBankQuestion]]] = defaultdict(lambda: defaultdict(list))
        for q in questions:
            skill_stats[q.skill][q.difficulty_level].append(q)

        supported_skills = sorted(skill_stats.keys())
        skill_reports = []
        incomplete_skills = []
        resume_skill_coverage = {}

        for skill in supported_skills:
            by_difficulty = {}
            topics_covered = set()
            is_complete = True
            missing_difficulties = []

            for diff in range(1, 6):
                questions_at_diff = skill_stats[skill].get(diff, [])
                by_difficulty[diff] = len(questions_at_diff)
                for q in questions_at_diff:
                    topics_covered.add(q.topic)

                if len(questions_at_diff) < MIN_QUESTIONS_PER_SKILL_DIFFICULTY:
                    is_complete = False
                    missing_difficulties.append(diff)

            if not is_complete:
                incomplete_skills.append(skill)

            skill_reports.append(QuestionBankCoverageReport(
                skill=skill,
                total_questions=sum(by_difficulty.values()),
                by_difficulty=by_difficulty,
                topics_covered=sorted(topics_covered),
                is_complete=is_complete,
                missing_difficulties=missing_difficulties,
            ))
            
            # Build resume skill coverage if resume_id provided
            if resume_id:
                # This would be populated by the caller with resume-specific data
                pass

        overall_complete = len(incomplete_skills) == 0

        return QuestionBankCoverageSummary(
            supported_skills=supported_skills,
            total_questions=len(questions),
            skill_reports=skill_reports,
            overall_complete=overall_complete,
            incomplete_skills=incomplete_skills,
            threshold_per_level=MIN_QUESTIONS_PER_SKILL_DIFFICULTY,
            resume_skill_coverage=resume_skill_coverage if resume_skill_coverage else None,
        )


question_bank_service = QuestionBankService()