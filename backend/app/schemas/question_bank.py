from uuid import UUID
from datetime import datetime
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field, ConfigDict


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
    is_complete: bool  # >= 30 questions per difficulty
    missing_difficulties: List[int]


class QuestionBankCoverageSummary(BaseModel):
    supported_skills: List[str]
    total_questions: int
    skill_reports: List[QuestionBankCoverageReport]
    overall_complete: bool
    incomplete_skills: List[str]


class QuestionBankSelectionRequest(BaseModel):
    candidate_skills: List[str] = Field(..., description="Candidate's extracted technical skills")
    difficulty: int = Field(..., ge=1, le=5, description="Interview difficulty level")
    count: int = Field(default=3, ge=1, le=10, description="Number of questions to select")
    candidate_id: Optional[UUID] = Field(default=None, description="Candidate user ID for history tracking")
    exclude_question_ids: Optional[List[UUID]] = Field(default=None, description="Question IDs to exclude")


class QuestionBankSelectionResult(BaseModel):
    questions: List[QuestionBankQuestionResponse]
    selected_skill_topics: List[str]
    diversity_score: float  # 0-1, higher = more diverse


class CandidateQuestionHistoryResponse(BaseModel):
    id: UUID
    candidate_id: UUID
    question_bank_question_id: UUID
    session_id: Optional[UUID]
    asked_at: datetime
    was_evaluated: bool
    score: Optional[int]

    model_config = ConfigDict(from_attributes=True)
