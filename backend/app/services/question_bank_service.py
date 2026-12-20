import logging
import re
import yaml
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple, List
from uuid import UUID
from sqlalchemy.orm import Session
from sqlalchemy import func

from app.models.skill import Skill, SkillAlias
from app.models.question_bank import QuestionBankQuestion, CandidateQuestionHistory
from app.schemas.question_bank import (
    QuestionBankSelectionRequest,
    QuestionBankSelectionResult,
    QuestionSlotResult,
    SlotStatus,
    QuestionBankQuestionResponse,
    QuestionBankCoverageSummary,
    QuestionBankCoverageReport,
)
from app.core.config import settings

SKILL_ALIASES_PATH = Path(__file__).parent.parent.parent / "data" / "skill_aliases.yaml"

logger = logging.getLogger(__name__)


class QuestionBankService:
    """Manages the centralized Technical Skills Question Bank."""
    
    def __init__(self, db: Optional[Session] = None):
        """
        Initialize the service.
        
        Args:
            db: Optional database session to load cache from. If not provided,
                cache will be loaded from YAML file on first use.
        """
        # Instance-level cache for alias index
        self._alias_index: Dict[str, str] = {}
        # Maps normalized canonical_name -> canonical_name (TitleCase from YAML/DB)
        self._canonical_index: Dict[str, str] = {}
        # Maps canonical_name -> skill_id
        self._skill_id_index: Dict[str, int] = {}
        self._cache_loaded: bool = False
        self._db_session_used: Optional[Session] = None  # Track which session was used for loading
        self._db: Optional[Session] = None  # Store database session for internal use
        
        # If DB provided, load from database; otherwise load from YAML as baseline
        if db is not None:
            self._db = db
            self._ensure_cache_loaded(db)
        else:
            try:
                self._load_fallback_aliases()
            except FileNotFoundError:
                logger.warning("Skill aliases YAML file not found; cache will be loaded from database on first use")
                self._alias_index = {}
                self._canonical_index = {}
                self._skill_id_index = {}
                self._cache_loaded = False
    
    def _ensure_cache_loaded(self, db: Session):
        """Load alias and canonical indexes from database into memory.
        
        Args:
            db: Database session to load from. Must be provided.
        """
        # Always reload if using a different database session
        if self._cache_loaded and self._db_session_used is db:
            return
        
        self._db = db
        
        try:
            # Load canonical skills index (normalized canonical_name -> canonical_name)
            skills = db.query(Skill.id, Skill.canonical_name).all()
            for skill_id, canonical_name in skills:
                norm = self._normalize_text(canonical_name)
                self._canonical_index[norm] = canonical_name
                self._skill_id_index[canonical_name] = skill_id
            
            # Load aliases index (alias -> canonical_name)
            aliases = db.query(SkillAlias.alias, Skill.canonical_name).join(
                Skill, SkillAlias.skill_id == Skill.id
            ).all()
            for alias, canonical_name in aliases:
                self._alias_index[alias.lower()] = canonical_name
            
            self._cache_loaded = True
            self._db_session_used = db
            logger.info(f"Loaded skill cache: {len(self._canonical_index)} canonical skills, {len(self._alias_index)} aliases")
        except Exception as e:
            logger.warning(f"Failed to load skill cache from database: {e}. Keeping YAML fallback.")
    
    def _load_fallback_aliases(self):
        """Load aliases from YAML file as fallback.
        
        Raises:
            FileNotFoundError: If the skill aliases file is not found.
            yaml.YAMLError: If the YAML file is malformed.
            ValueError: If the YAML structure is invalid (missing 'skill_aliases' key,
                       or 'skill_aliases' is not a dict, or aliases are not lists/strings).
        """
        if not SKILL_ALIASES_PATH.exists():
            raise FileNotFoundError(f"Skill aliases file not found at {SKILL_ALIASES_PATH}")
        
        try:
            with open(SKILL_ALIASES_PATH, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f)
        except yaml.YAMLError as e:
            raise yaml.YAMLError(f"Failed to parse skill aliases YAML at {SKILL_ALIASES_PATH}: {e}")
        
        if not isinstance(data, dict):
            raise ValueError("Skill aliases YAML must be a dictionary")
        
        if "skill_aliases" not in data:
            raise ValueError("YAML must contain 'skill_aliases' key")
        
        for canonical, aliases in data["skill_aliases"].items():
            if not isinstance(aliases, list):
                raise ValueError(f"Aliases for {canonical} must be a list")
            for alias in aliases:
                if not isinstance(alias, str):
                    raise ValueError(f"Alias must be a string, got {type(alias)}")
                self._alias_index[alias.lower()] = canonical
        
        self._cache_loaded = True
        self._db_session_used = None
        logger.info(f"Loaded skill cache from YAML: {len(self._canonical_index)} canonical skills, {len(self._alias_index)} aliases")

    @staticmethod
    def _normalize_text(text: str) -> str:
        """Normalize text for consistent matching: lowercase, trim, collapse whitespace, unify separators."""
        if not text:
            return ""
        cleaned = text.lower().strip()
        cleaned = cleaned.replace('_', ' ').replace('-', ' ')
        cleaned = re.sub(r'\s+', ' ', cleaned)
        return cleaned

    def resolve_skill(self, skill: str, db: Optional[Session] = None) -> Optional[int]:
        """Resolve a skill name to its skill_id.
        
        Supports both calling conventions:
        - resolve_skill(skill_name)  (new)
        - resolve_skill(skill_name, db)  (legacy)
        """
        if db is not None:
            self._ensure_cache_loaded(db)
        norm = self._normalize_text(skill)
        canonical = self._canonical_index.get(norm)
        if not canonical:
            # Try alias index
            canonical = self._alias_index.get(norm)
        if not canonical:
            return None
        return self._skill_id_index.get(canonical)

    def select_questions_for_candidate(
        self,
        request_or_db,
        request=None
    ) -> QuestionBankSelectionResult:
        """
        Select questions for the Skills phase with per-slot status reporting.
        Supports both calling conventions:
        - select_questions_for_candidate(request, db=None)  (new)
        - select_questions_for_candidate(db, request)       (legacy)
        """
        # Detect calling convention
        if request is None:
            # New convention: first arg is request, second is db
            request = request_or_db
            db = None
        else:
            # Legacy convention: first arg is db, second is request
            db = request_or_db
        
        # Ensure cache is loaded (use passed db or instance db)
        self._ensure_cache_loaded(db or self._db)
        
        # Normalize candidate skills via resolve_skill
        normalized_skills = []
        resolved_skill_names = set()  # Track skills that were successfully resolved to skill_id
        for s in request.candidate_skills:
            skill_id = self.resolve_skill(s)
            if skill_id:
                # Get canonical name for this skill_id
                canonical = next((k for k, v in self._skill_id_index.items() if v == skill_id), None)
                if canonical:
                    normalized_skills.append(canonical)
                    resolved_skill_names.add(canonical)
                else:
                    normalized_skills.append(s)
            else:
                normalized_skills.append(s)
        
        # Get candidate's history to avoid repetition
        excluded_ids = set()
        if request.candidate_id:
            history = self._db.query(CandidateQuestionHistory).filter(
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
            skill_counts = self._db.query(
                QuestionBankQuestion.skill_id,
                func.count(QuestionBankQuestion.id)
            ).filter(
                QuestionBankQuestion.is_active == True,
                QuestionBankQuestion.skill_id.isnot(None)
            ).group_by(QuestionBankQuestion.skill_id).all()
            skill_count_map = {s: c for s, c in skill_counts}
            skill_priority = sorted(
                [s for s in normalized_skills if s in skill_count_map],
                key=lambda s: skill_count_map.get(s, 0)
            )
        
        slots = []
        selected = []
        selected_topics = set()
        total_missing_skill = 0
        total_missing_level = 0
        total_fallback_used = 0
        
        for slot_index, target_difficulty in enumerate(difficulties):
            # Determine target skill for this slot (cycle through skills in priority order)
            target_skill = skill_priority[slot_index % len(skill_priority)] if skill_priority else None
            
            slot_result = self._fill_slot(
                slot_index=slot_index,
                target_skill=target_skill,
                target_difficulty=target_difficulty,
                normalized_skills=normalized_skills,
                resolved_skill_names=resolved_skill_names,
                excluded_ids=excluded_ids,
                selected=selected,
                selected_topics=selected_topics,
                request=request,
                fallback_to_adjacent=request.fallback_to_adjacent_levels,
                max_level_delta=2,
            )
            
            slots.append(slot_result)
            if slot_result.question:
                selected.append(slot_result.question)
                selected_topics.add(slot_result.question.topic)
            
            # Track missing/fallback counts
            if slot_result.status == SlotStatus.MISSING_SKILL.value:
                total_missing_skill += 1
            elif slot_result.status == SlotStatus.MISSING_LEVEL.value:
                total_missing_level += 1
            elif slot_result.status == SlotStatus.FALLBACK_USED.value:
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
        slot_index: int,
        target_skill: Optional[str],
        target_difficulty: int,
        normalized_skills: List[str],
        resolved_skill_names: set,
        excluded_ids: set,
        selected: List,
        selected_topics: set,
        request: QuestionBankSelectionRequest,
        fallback_to_adjacent: bool,
        max_level_delta: int,
    ):
        """Fill a single slot with the best available question."""
        from app.schemas.question_bank import QuestionSlotResult, SlotStatus
        
        # Try exact match first (using skill_id for better performance)
        if target_skill:
            # Get skill_id for target_skill
            target_skill_id = self.resolve_skill(target_skill)
            
            if target_skill_id:
                questions = self._db.query(QuestionBankQuestion).filter(
                    QuestionBankQuestion.skill_id == target_skill_id,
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
        if target_skill:
            for skill in normalized_skills:
                if skill == target_skill:
                    continue
                skill_id = self.resolve_skill(skill)
                if skill_id:
                    questions = self._db.query(QuestionBankQuestion).filter(
                        QuestionBankQuestion.skill_id == skill_id,
                        QuestionBankQuestion.difficulty_level == target_difficulty,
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
                                reason=f"Skill '{target_skill}' not available at level {target_difficulty}; used '{skill}' instead",
                                question=QuestionBankQuestionResponse.model_validate(q),
                                fallback_details={"fallback_type": "skill_substitution", "original_skill": target_skill, "used_skill": skill},
                            )
        
        # Fallback 2: Try adjacent difficulty levels for same skill
        if target_skill:
            target_skill_id = self.resolve_skill(target_skill)
            if target_skill_id:
                for delta in range(1, 3):  # max 2 levels up/down
                    for direction in [-1, 1]:
                        adj_difficulty = target_difficulty + (delta * direction)
                        if 1 <= adj_difficulty <= 5:
                            questions = self._db.query(QuestionBankQuestion).filter(
                                QuestionBankQuestion.skill_id == target_skill_id,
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
        reason = "Skill not in question bank" if target_skill and target_skill not in resolved_skill_names else f"No questions at difficulty {target_difficulty} for skill '{target_skill}'"
        status = SlotStatus.MISSING_SKILL if target_skill and target_skill not in resolved_skill_names else SlotStatus.MISSING_LEVEL
        
        return QuestionSlotResult(
            slot_index=slot_index,
            target_difficulty=target_difficulty,
            target_skill=target_skill,
            status=status,
            reason=reason,
        )

    def record_usage(
        self,
        candidate_id: UUID,
        question_id: UUID,
        session_id: UUID,
        was_evaluated: bool = False,
        score: Optional[int] = None,
    ) -> bool:
        """Record that a question was shown to a candidate."""
        from app.models.question_bank import CandidateQuestionHistory
        from datetime import datetime, timezone
        
        # Avoid duplicate records
        existing = self._db.query(CandidateQuestionHistory).filter(
            CandidateQuestionHistory.candidate_id == candidate_id,
            CandidateQuestionHistory.question_bank_question_id == question_id,
            CandidateQuestionHistory.session_id == session_id
        ).first()
        if existing:
            return False
        
        candidate_history = CandidateQuestionHistory(
            id=uuid4(),
            candidate_id=candidate_id,
            question_bank_question_id=question_id,
            session_id=session_id,
            asked_at=datetime.now(timezone.utc),
            was_evaluated=was_evaluated,
            score=score
        )
        self._db.add(candidate_history)
        self._db.commit()
        return True


    def invalidate_cache(self):
        """Invalidate the skill/alias cache, forcing reload on next database operation."""
        self._canonical_index.clear()
        self._alias_index.clear()
        self._skill_id_index.clear()
        self._cache_loaded = False
        self._db_session_used = None
        logger.info("Question bank skill cache invalidated")

    def clear_cache(self):
        """Alias for invalidate_cache for backward compatibility."""
        self.invalidate_cache()

    # Backward-compatible methods for tests
    def refresh_skill_coverage(self, db: Optional[Session] = None) -> None:
        """Recalculate skill_coverage table from current question bank data.
        
        Supports both calling conventions:
        - refresh_skill_coverage()  (new, uses self._db)
        - refresh_skill_coverage(db)  (legacy)
        """
        db = db or self._db
        if db is None:
            logger.warning("No database session available for refresh_skill_coverage")
            return
        
        from app.models.question_bank import SkillCoverage
        from sqlalchemy import func, case as sa_case
        
        # Get all questions grouped by skill/topic/difficulty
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
        
        for stat in stats:
            coverage = db.query(SkillCoverage).filter(
                SkillCoverage.skill == stat.skill,
                SkillCoverage.topic == stat.topic,
                SkillCoverage.difficulty_level == stat.difficulty_level
            ).first()
            if coverage:
                coverage.total_questions = stat.total_count
                coverage.active_questions = stat.active_count or 0
                coverage.used_questions = stat.used_count or 0
                coverage.avg_quality_score = int(stat.avg_quality) if stat.avg_quality else 0
            else:
                coverage = SkillCoverage(
                    skill=stat.skill,
                    topic=stat.topic,
                    difficulty_level=stat.difficulty_level,
                    total_questions=stat.total_count,
                    active_questions=stat.active_count or 0,
                    used_questions=stat.used_count or 0,
                    avg_quality_score=int(stat.avg_quality) if stat.avg_quality else 0,
                )
                db.add(coverage)
        db.commit()
        logger.info("Skill coverage refreshed")

    def get_coverage_report(self, db: Optional[Session] = None, resume_id: Optional[UUID] = None) -> QuestionBankCoverageSummary:
        """Generate completeness report for the question bank.
        
        Supports both calling conventions:
        - get_coverage_report(resume_id=None)  (new, uses self._db)
        - get_coverage_report(db, resume_id=None)  (legacy)
        """
        # Detect calling convention
        if isinstance(db, UUID) or db is None:
            # New convention: first arg is resume_id (or None), db is self._db
            resume_id = db
            db = self._db
        else:
            # Legacy convention: first arg is db, second is resume_id
            pass
        
        if db is None:
            logger.warning("No database session available for get_coverage_report")
            return QuestionBankCoverageSummary(
                total_questions=0,
                supported_skills=[],
                skill_reports=[],
                incomplete_skills=[],
                resume_skill_coverage={}
            )
        
        # Get all active questions grouped by skill and difficulty
        questions = db.query(QuestionBankQuestion).filter(
            QuestionBankQuestion.is_active == True
        ).all()

        from collections import defaultdict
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
                if questions_at_diff:
                    by_difficulty[diff] = len(questions_at_diff)
                    topics_covered.update(q.topic for q in questions_at_diff)
                else:
                    is_complete = False
                    missing_difficulties.append(diff)

            skill_reports.append({
                "skill": skill,
                "total_questions": sum(by_difficulty.values()),
                "by_difficulty": by_difficulty,
                "topics_covered": sorted(topics_covered),
                "is_complete": is_complete,
                "missing_difficulties": missing_difficulties,
            })

            if not is_complete:
                incomplete_skills.append(skill)

        # Build proper schema objects
        skill_report_objects = []
        for report in skill_reports:
            skill_report_objects.append(QuestionBankCoverageReport(
                skill=report["skill"],
                total_questions=report["total_questions"],
                by_difficulty=report["by_difficulty"],
                topics_covered=report["topics_covered"],
                is_complete=report["is_complete"],
                missing_difficulties=report["missing_difficulties"],
            ))

        return QuestionBankCoverageSummary(
            total_questions=len(questions),
            supported_skills=supported_skills,
            skill_reports=skill_report_objects,
            overall_complete=len(incomplete_skills) == 0,
            incomplete_skills=incomplete_skills,
            resume_skill_coverage=resume_skill_coverage
        )

    def record_question_usage(
        self,
        db: Session,
        question_id: UUID,
        session_id: UUID,
        candidate_id: UUID
    ) -> None:
        """Record that a question was used in a session for a candidate.
        
        Supports both calling conventions:
        - record_question_usage(db, question_id, session_id, candidate_id)  (legacy)
        - record_question_usage(question_id, session_id, candidate_id)  (new, uses self._db)
        """
        # For backward compatibility, db is required
        from app.models.question_bank import CandidateQuestionHistory
        
        history = CandidateQuestionHistory(
            candidate_id=candidate_id,
            question_bank_question_id=question_id,
            session_id=session_id,
            asked_at=datetime.now(timezone.utc),
            was_evaluated=False,
        )
        db.add(history)
        db.commit()
        logger.info(f"Recorded question usage: question_id={question_id}, session_id={session_id}, candidate_id={candidate_id}")


# Module-level instance for backward compatibility
# Uses YAML fallback by default; methods accept db session for database operations
question_bank_service = QuestionBankService()


def get_question_bank_service(db: Optional[Session] = None) -> QuestionBankService:
    """Get a QuestionBankService instance with proper cache initialization.
    
    Args:
        db: Optional database session. If provided, the service cache will be loaded from the database.
            If None, the service will use YAML fallback data only.
    
    Returns:
        A QuestionBankService instance with properly loaded cache.
    """
    return QuestionBankService(db)