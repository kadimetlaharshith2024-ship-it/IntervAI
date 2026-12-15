from uuid import UUID
from datetime import datetime
from typing import List, Optional, Dict, Any, Annotated
from pydantic import BaseModel, Field, ConfigDict
from enum import Enum


class SlotStatus(Enum):
    """Status of a question slot in the selection result."""
    FILLED = "filled"
    MISSING_SKILL = "missing_skill"
    MISSING_LEVEL = "missing_level"
    FALLBACK_USED = "fallback_used"


class QuestionSlotResult(BaseModel):
    """Result for a single question slot."""
    model_config = ConfigDict(use_enum_values=False, from_attributes=True)
    
    slot_index: int = Field(..., ge=0, description="0-based index of the slot")
    target_difficulty: int = Field(..., ge=1, le=5, description="Target difficulty for this slot")
    target_skill: Optional[str] = Field(default=None, description="Target skill for this slot (if specified)")
    status: Annotated[SlotStatus, Field(..., description="Status of this slot", strict=True)]
    reason: Optional[str] = Field(default=None, description="Reason if slot not filled ideally")
    question: Optional[Any] = Field(default=None, description="Selected question (if filled)")
    fallback_details: Optional[Dict[str, Any]] = Field(default=None, description="Details if fallback was used")


class QuestionBankQuestionCreate(BaseModel):
    question_id: str = Field(..., min_length=1, max_length=50, description="Unique human-readable ID (e.g., JAVA_L2_001)")
    skill: str = Field(..., min_length=1, max_length=100, description="Canonical skill name")
    topic: str = Field(..., min_length=1, max_length=100, description="Topic area within the skill")
    difficulty_level: int = Field(..., ge=1, le=5, description="Difficulty level 1-5")
    question_type: str = Field(default="Conceptual", max_length=50, description="Question type classification")
    question: str = Field(..., min_length=10, description="The actual question text")
    expected_concepts: List[str] = Field(default_factory=list, description="Expected concepts for evaluation")
    evaluation_rubric: Optional[Dict[str, Any]] = Field(default=None, description="Evaluation rubric weights")
    is_active: bool = Field(default=True, description="Active/inactive status")
    source: Optional[str] = Field(default=None, max_length=50, description="Source of the question")
    author: Optional[str] = Field(default=None, max_length=100, description="Author of the question")


class QuestionBankQuestionUpdate(BaseModel):
    topic: Optional[str] = Field(default=None, max_length=100)
    difficulty_level: Optional[int] = Field(default=None, ge=1, le=5)
    question_type: Optional[str] = Field(default=None, max_length=50)
    question: Optional[str] = Field(default=None, min_length=10)
    expected_concepts: Optional[List[str]] = Field(default=None)
    evaluation_rubric: Optional[Dict[str, Any]] = Field(default=None)
    is_active: Optional[bool] = Field(default=None)
    version: Optional[int] = Field(default=None, ge=1)


class QuestionBankQuestionResponse(BaseModel):
    id: UUID
    question_id: str
    skill: str
    topic: str
    difficulty_level: int
    question_type: str
    question: str
    expected_concepts: List[str]
    evaluation_rubric: Optional[Dict[str, Any]]
    is_active: bool
    version: int
    source: Optional[str]
    author: Optional[str]
    created_at: datetime
    updated_at: Optional[datetime]

    model_config = ConfigDict(from_attributes=True)


class QuestionBankImportRequest(BaseModel):
    source_file: str = Field(..., description="Path to JSON file to import")
    overwrite_existing: bool = Field(default=False, description="Whether to overwrite existing questions")


class QuestionBankImportResponse(BaseModel):
    import_log_id: UUID
    total_questions: int
    imported_count: int
    skipped_count: int
    error_count: int
    status: str
    message: str


class QuestionBankCoverageReport(BaseModel):
    skill: str
    total_questions: int
    by_difficulty: Dict[int, int]  # difficulty -> count
    topics_covered: List[str]
    is_complete: bool
    missing_difficulties: List[int]


class QuestionBankCoverageSummary(BaseModel):
    supported_skills: List[str]
    total_questions: int
    skill_reports: List[QuestionBankCoverageReport]
    overall_complete: bool
    incomplete_skills: List[str]
    threshold_per_level: int = Field(default=5, description="Minimum questions per difficulty level")
    resume_skill_coverage: Optional[Dict[str, Dict[int, int]]] = Field(default=None, description="Per-skill per-level coverage for a specific resume")


class QuestionBankSelectionRequest(BaseModel):
    candidate_skills: List[str] = Field(..., description="Candidate's extracted technical skills (in resume order)")
    difficulties: List[int] = Field(default=[3, 3, 3], description="Target difficulty per slot (e.g., [3,3,3] for 3 questions at level 3)")
    count: int = Field(default=3, ge=1, le=10, description="Number of questions to select")
    candidate_id: Optional[UUID] = Field(default=None, description="Candidate user ID for history tracking")
    exclude_question_ids: Optional[List[UUID]] = Field(default=None, description="Question IDs to exclude")
    prefer_resume_order: bool = Field(default=True, description="Prefer skills in resume order over bank coverage")
    fallback_to_adjacent_levels: bool = Field(default=True, description="Allow falling back to adjacent difficulty levels")
    max_level_delta: int = Field(default=1, ge=0, le=2, description="Max difficulty delta for fallback")


class QuestionSlotResult(BaseModel):
    """Result for a single question slot."""
    slot_index: int = Field(..., ge=0, description="0-based index of the slot")
    target_difficulty: int = Field(..., ge=1, le=5, description="Target difficulty for this slot")
    target_skill: Optional[str] = Field(default=None, description="Target skill for this slot (if specified)")
    status: str = Field(..., description="Status of this slot: filled, missing_skill, missing_level, fallback_used")
    reason: Optional[str] = Field(default=None, description="Reason if slot not filled ideally")
    question: Optional[Any] = Field(default=None, description="Selected question (if filled)")
    fallback_details: Optional[Dict[str, Any]] = Field(default=None, description="Details if fallback was used")

    model_config = ConfigDict(from_attributes=True)


class QuestionBankSelectionResult(BaseModel):
    """Structured result with per-slot status."""
    slots: List[QuestionSlotResult] = Field(..., description="Per-slot results")
    total_requested: int = Field(..., description="Total number of slots requested")
    total_filled: int = Field(..., description="Number of slots filled with questions")
    total_missing_skill: int = Field(default=0, description="Slots missing due to unknown skill")
    total_missing_level: int = Field(default=0, description="Slots missing due to no questions at target level")
    total_fallback_used: int = Field(default=0, description="Slots filled via fallback")
    diversity_score: float = Field(default=0.0, ge=0.0, le=1.0, description="Diversity score 0-1")
    notes: List[str] = Field(default_factory=list, description="Notes about selection process")


class CandidateQuestionHistoryResponse(BaseModel):
    id: UUID
    candidate_id: UUID
    question_bank_question_id: UUID
    session_id: Optional[UUID]
    asked_at: datetime
    was_evaluated: bool
    score: Optional[int]

    model_config = ConfigDict(from_attributes=True)