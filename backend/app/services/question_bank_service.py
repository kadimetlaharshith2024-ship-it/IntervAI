import json
import logging
import uuid
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Dict, Any, Optional, Set, Tuple
from uuid import UUID

import yaml
from fastapi import HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import func, or_, case as sa_case

from app.models.question_bank import QuestionBankQuestion, QuestionBankImportLog, CandidateQuestionHistory, QuestionUsageHistory, SkillCoverage
from app.models.user import User
from app.models.skill import Skill, SkillAlias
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

# Path to skill aliases data file (fallback only)
SKILL_ALIASES_PATH = Path(__file__).parent.parent / "resources" / "skill_aliases.yaml"


class QuestionBankService:
    """Manages the centralized Technical Skills Question Bank."""
    
    # Class-level cache for alias index (shared across instances)
    # Maps normalized alias -> canonical_name (TitleCase from YAML/DB)
    _alias_index: Dict[str, str] = {}
    # Maps normalized canonical_name -> canonical_name (TitleCase from YAML/DB)
    _canonical_index: Dict[str, str] = {}
    # Maps canonical_name -> skill_id
    _skill_id_index: Dict[str, int] = {}
    _cache_loaded: bool = False
    _db_session_used: Optional[Session] = None  # Track which session was used for loading
    
    def __init__(self, db: Optional[Session] = None):
        """
        Initialize the service.
        
        Args:
            db: Optional database session to load cache from. If not provided,
                cache will be loaded from YAML file on first use.
        """
        # Always load from YAML as baseline (tests use this without DB)
        # Force reload if cache not loaded or if we're in a test context without DB
        if not self._cache_loaded or db is None:
            self._load_fallback_aliases()
        # If DB provided, upgrade cache with DB data
        if db is not None:
            self._ensure_cache_loaded(db)
    
    @classmethod
    def _ensure_cache_loaded(cls, db: Session):
        """Load alias and canonical indexes from database into memory.
        
        Args:
            db: Database session to load from. Must be provided.
        """
        if cls._cache_loaded and cls._db_session_used is db:
            return
        
        try:
            # Load canonical skills index (normalized canonical_name -> canonical_name)
            skills = db.query(Skill.id, Skill.canonical_name).all()
            for skill_id, canonical_name in skills:
                norm = cls._normalize_text(canonical_name)
                cls._canonical_index[norm] = canonical_name
                cls._skill_id_index[canonical_name] = skill_id
            
            # Load aliases index (alias -> canonical_name)
            aliases = db.query(SkillAlias.alias, Skill.canonical_name).join(
                Skill, SkillAlias.skill_id == Skill.id
            ).all()
            for alias, canonical_name in aliases:
                cls._alias_index[alias.lower()] = canonical_name
            
            cls._cache_loaded = True
            cls._db_session_used = db
            logger.info(f"Loaded skill cache: {len(cls._canonical_index)} canonical skills, {len(cls._alias_index)} aliases")
        except Exception as e:
            logger.warning(f"Failed to load skill cache from database: {e}. Keeping YAML fallback.")
    
    @classmethod
    def _load_fallback_aliases(cls):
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
            raise ValueError(f"Skill aliases YAML must be a dictionary, got {type(data).__name__}")
        
        skill_aliases = data.get('skill_aliases')
        if skill_aliases is None:
            raise ValueError(f"Skill aliases YAML missing required 'skill_aliases' key at {SKILL_ALIASES_PATH}")
        
        if not isinstance(skill_aliases, dict):
            raise ValueError(f"'skill_aliases' must be a dictionary, got {type(skill_aliases).__name__}")
        
        for canonical, aliases_list in skill_aliases.items():
            if not isinstance(aliases_list, list):
                raise ValueError(f"Aliases for '{canonical}' must be a list, got {type(aliases_list).__name__}")
            for alias in aliases_list:
                if not isinstance(alias, str):
                    raise ValueError(f"Alias must be a string, got {type(alias).__name__} in '{canonical}'")
                cls._alias_index[alias.lower()] = canonical
        
        # Also populate canonical index from YAML keys
        for canonical in skill_aliases.keys():
            norm = cls._normalize_text(canonical)
            cls._canonical_index[norm] = canonical
        
        cls._cache_loaded = True
        logger.info(f"Loaded fallback aliases: {len(cls._alias_index)} aliases, {len(cls._canonical_index)} canonical skills")
    
    @classmethod
    def clear_cache(cls):
        """Clear the cache and force reload on next use."""
        cls._alias_index.clear()
        cls._canonical_index.clear()
        cls._skill_id_index.clear()
        cls._cache_loaded = False
        cls._db_session_used = None
    
    @staticmethod
    def _normalize_text(text: str) -> str:
        """Normalize text for consistent matching: lowercase, trim, collapse whitespace, unify separators."""
        if not text:
            return ""
        cleaned = text.lower().strip()
        cleaned = cleaned.replace('_', ' ').replace('-', ' ')
        cleaned = re.sub(r'\s+', ' ', cleaned)
        return cleaned
    
    def normalize_skill(self, skill: str) -> str:
        """Normalize a skill name to its canonical form (TitleCase from YAML/DB).
        
        Matching order:
        1. Exact alias match (case-insensitive, normalized)
        2. Exact canonical name match (case-insensitive, normalized)
        3. Fall through - return original skill name (preserving case for unknown skills)
        
        Single-letter skills (C, R, Go) are protected by the alias definitions
        which use space-padded tokens for whole-token matching.
        
        Returns: TitleCase canonical skill name for known skills, original case for unknown
        """
        if not skill:
            return skill
        
        normalized = self._normalize_text(skill)
        
        # 1. Check alias index (exact match)
        if normalized in self._alias_index:
            return self._alias_index[normalized]
        
        # 2. Check canonical index (exact match)
        if normalized in self._canonical_index:
            return self._canonical_index[normalized]
        
        # 3. Fall through - return original skill name (preserving case for unknown skills)
        return skill
    
    def resolve_skill(self, raw_skill: str, db: Optional[Session] = None) -> Optional[int]:
        """Resolve a raw skill string to a skill_id.
        
        Resolution order:
        1. Normalize and check alias index
        2. Check canonical index
        3. Optional: High-threshold fuzzy/embedding match (logged for review)
        
        Returns skill_id or None if not found.
        """
        if not raw_skill:
            return None
        
        # Ensure cache is loaded if db provided
        if db is not None:
            self._ensure_cache_loaded(db)
        
        normalized = self._normalize_text(raw_skill)
        
        # 1. Check alias index
        if normalized in self._alias_index:
            canonical = self._alias_index[normalized]
            return self._skill_id_index.get(canonical)
        
        # 2. Check canonical index
        if normalized in self._canonical_index:
            canonical = self._canonical_index[normalized]
            return self._skill_id_index.get(canonical)
        
        # 3. Optional fuzzy match (high threshold) - log for review
        fuzzy_match = self._fuzzy_match(normalized, db)
        if fuzzy_match:
            logger.info(f"Fuzzy skill match: '{raw_skill}' -> '{fuzzy_match[0]}' (score: {fuzzy_match[1]:.2f})")
            return fuzzy_match[0][1]  # Return skill_id
        
        return None
    
    def _fuzzy_match(self, normalized: str, db: Optional[Session] = None) -> Optional[Tuple[Tuple[str, int], float]]:
        """Optional fuzzy match with high threshold. Returns ((canonical_name, skill_id), score) or None."""
        if len(normalized) < 3:
            return None
        
        best_match = None
        best_score = 0.0
        
        # Check against canonical names
        for canonical_norm, canonical in self._canonical_index.items():
            # Simple substring match as fuzzy
            if normalized in canonical_norm or canonical_norm in normalized:
                # Calculate similarity
                shorter = min(len(normalized), len(canonical_norm))
                longer = max(len(normalized), len(canonical_norm))
                score = shorter / longer if longer > 0 else 0
                
                if score > 0.8 and score > best_score:
                    skill_id = self._skill_id_index.get(canonical)
                    if skill_id:
                        best_match = ((canonical, skill_id), score)
                        best_score = score
        
        if best_match and best_score > 0.85:
            return best_match
        return None
    
    def create_question(self, db: Session, data: QuestionBankQuestionCreate) -> QuestionBankQuestionResponse:
        """Create a new question bank entry."""
        # Check for duplicate question_id
        existing = db.query(QuestionBankQuestion).filter(
            QuestionBankQuestion.question_id == data.question_id
        ).first()
        if existing:
            raise HTTPException(status_code=409, detail=f"Question ID '{data.question_id}' already exists.")
        
        # Resolve skill to skill_id
        skill_id = self.resolve_skill(data.skill, db)
        if skill_id is None:
            # Use provided skill as fallback, but warn
            logger.warning(f"Could not resolve skill '{data.skill}' to skill_id, storing without skill_id")
        
        question = QuestionBankQuestion(
            question_id=data.question_id,
            skill=data.skill,
            skill_id=skill_id,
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
                    # Import validation
                    validation_errors, validation_warnings = self._validate_question_data(q_data, idx)
                    if validation_errors:
                        for err in validation_errors:
                            errors.append({"index": idx, "error": err, "data": q_data})
                        import_log.error_count += len(validation_errors)
                        continue
                    
                    # Determine review_status: pending if there are warnings, draft otherwise
                    review_status = "pending" if validation_warnings else "draft"

                    # Resolve skill to skill_id
                    skill_id = self.resolve_skill(q_data.get("skill", ""), db)
                    
                    # Check for existing
                    existing = db.query(QuestionBankQuestion).filter(
                        QuestionBankQuestion.question_id == q_data.get("question_id")
                    ).first()

                    if existing:
                        if request.overwrite_existing:
                            # Update existing
                            existing.skill = q_data.get("skill", "")
                            existing.skill_id = skill_id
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
                            skill=q_data.get("skill", ""),
                            skill_id=skill_id,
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
        # Ensure cache is loaded
        self._ensure_cache_loaded(db)
        
        # Normalize candidate skills via resolve_skill
        normalized_skills = []
        resolved_skill_names = set()  # Track skills that were successfully resolved to skill_id
        for s in request.candidate_skills:
            skill_id = self.resolve_skill(s, db)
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
                resolved_skill_names=resolved_skill_names,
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
        resolved_skill_names: set,
        excluded_ids: set,
        selected: List,
        selected_topics: set,
        request,
        fallback_to_adjacent: bool,
        max_level_delta: int,
    ):
        """Fill a single slot with the best available question."""
        from app.schemas.question_bank import QuestionSlotResult, SlotStatus
        
        # Try exact match first (using skill_id for better performance)
        if target_skill:
            # Get skill_id for target_skill
            target_skill_id = self.resolve_skill(target_skill, db)
            
            if target_skill_id:
                questions = db.query(QuestionBankQuestion).filter(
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
        if fallback_to_adjacent:
            for skill in normalized_skills:
                if skill == target_skill:
                    continue
                skill_id = self.resolve_skill(skill, db)
                if skill_id:
                    questions = db.query(QuestionBankQuestion).filter(
                        QuestionBankQuestion.skill_id == skill_id,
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
            target_skill_id = self.resolve_skill(target_skill, db)
            if target_skill_id:
                for delta in range(1, 3):  # max 2 levels up/down
                    for direction in [-1, 1]:
                        adj_difficulty = target_difficulty + (delta * direction)
                        if 1 <= adj_difficulty <= 5:
                            questions = db.query(QuestionBankQuestion).filter(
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

    def refresh_skill_coverage(self, db: Session) -> None:
        """Recalculate skill_coverage table from current question bank data."""
        from app.models.question_bank import SkillCoverage
        
        # Get all questions grouped by skill/topic/difficulty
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

    def record_question_usage(
        self,
        db: Session,
        question_id: UUID,
        session_id: UUID,
        candidate_id: Optional[UUID] = None,
        was_evaluated: bool = False,
        score: Optional[int] = None,
        session_type: str = "interview"
    ) -> bool:
        """Record that a question was used in a session.
        
        Returns True if a new record was created, False if it already existed (idempotent).
        """
        from app.models.question_bank import QuestionUsageHistory, SkillCoverage, CandidateQuestionHistory
        from uuid import uuid4
        from datetime import datetime, timezone
        
        # Defensive: validate question_id is a valid UUID and exists
        question = db.query(QuestionBankQuestion).filter(QuestionBankQuestion.id == question_id).first()
        if not question:
            logger.warning(f"record_question_usage: QuestionBankQuestion not found for id={question_id}")
            return False
        
        # Defensive: ensure question is a QuestionBankQuestion, not InterviewSession
        if not hasattr(question, 'skill'):
            logger.warning(f"record_question_usage: question object missing 'skill' attribute, type={type(question)}")
            return False
        
        # Check for existing record (idempotency) - unique on (question_id, session_id, session_type, candidate_id)
        existing = db.query(QuestionUsageHistory).filter(
            QuestionUsageHistory.question_id == question_id,
            QuestionUsageHistory.session_id == session_id,
            QuestionUsageHistory.session_type == session_type,
            QuestionUsageHistory.candidate_id == candidate_id
        ).first()
        
        if existing:
            return False  # Idempotent: already recorded
        
        usage = QuestionUsageHistory(
            id=uuid4(),
            question_id=question_id,
            session_id=session_id,
            candidate_id=candidate_id,
            skill=question.skill or "",  # Use question's skill field
            topic=question.topic,
            difficulty_level=question.difficulty_level or 0,
            session_type=session_type,
            was_evaluated=was_evaluated,
            score=score,
            created_at=datetime.now(timezone.utc)
        )
        
        db.add(usage)
        
        # Increment usage_count on the question
        question.usage_count = (question.usage_count or 0) + 1
        question.last_used_at = datetime.now(timezone.utc)
        
        # Update usage_by_session JSONB field
        session_id_str = str(session_id)
        if question.usage_by_session is None:
            question.usage_by_session = []
        if session_id_str not in question.usage_by_session:
            question.usage_by_session = question.usage_by_session + [session_id_str]
        
        # Force SQLAlchemy to detect the change
        from sqlalchemy.orm.attributes import flag_modified
        flag_modified(question, "usage_by_session")
        
        # Update skill_coverage
        if question.skill and question.topic:
            coverage = db.query(SkillCoverage).filter(
                SkillCoverage.skill == question.skill,
                SkillCoverage.topic == question.topic,
                SkillCoverage.difficulty_level == question.difficulty_level
            ).first()
            
            if not coverage:
                coverage = SkillCoverage(
                    skill=question.skill,
                    topic=question.topic,
                    difficulty_level=question.difficulty_level,
                    min_required=5,
                )
                db.add(coverage)
            
            coverage.used_questions = (coverage.used_questions or 0) + 1
            coverage.is_sufficient = (coverage.active_questions or 0) >= 5
            coverage.updated_at = datetime.now(timezone.utc)
        
        # Create CandidateQuestionHistory if candidate_id provided
        if candidate_id:
            # Check for existing candidate history (idempotent)
            existing_candidate = db.query(CandidateQuestionHistory).filter(
                CandidateQuestionHistory.candidate_id == candidate_id,
                CandidateQuestionHistory.question_bank_question_id == question_id,
                CandidateQuestionHistory.session_id == session_id
            ).first()
            
            if not existing_candidate:
                candidate_history = CandidateQuestionHistory(
                    id=uuid4(),
                    candidate_id=candidate_id,
                    question_bank_question_id=question_id,
                    session_id=session_id,
                    asked_at=datetime.now(timezone.utc),
                    was_evaluated=was_evaluated,
                    score=score
                )
                db.add(candidate_history)
        
        db.commit()
        return True


question_bank_service = QuestionBankService()