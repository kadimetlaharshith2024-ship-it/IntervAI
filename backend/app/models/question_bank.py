import uuid
from datetime import datetime
from sqlalchemy import Column, String, Text, Integer, DateTime, ForeignKey, Index, JSON, ARRAY, Boolean, func, Enum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from app.core.database import Base


class QuestionBankQuestion(Base):
    """
    Centralized Technical Skills Question Bank.
    Stores curated, validated questions for Technical Skills phase (Q1-Q3).
    Minimum 5 questions per skill per difficulty level (configurable).
    """
    __tablename__ = "question_bank_questions"
    __table_args__ = (
        Index("idx_qb_skill_difficulty", "skill", "difficulty_level"),
        Index("idx_qb_skill_topic", "skill", "topic"),
        Index("idx_qb_active", "is_active"),
        Index("idx_qb_question_id", "question_id", unique=True),
        {"extend_existing": True},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    
    # Unique human-readable ID (e.g., "JAVA_L2_001")
    question_id = Column(String(50), nullable=False, unique=True, index=True)
    
    # Skill normalization - maps to canonical skill names
    skill = Column(String(100), nullable=False, index=True)
    
    # Topic area within the skill (e.g., "Multithreading", "Collections", "JVM")
    topic = Column(String(100), nullable=False)
    
    # Difficulty level 1-5
    difficulty_level = Column(Integer, nullable=False, index=True)
    
    # Question type classification
    question_type = Column(String(50), nullable=False, default="Conceptual")
    
    # The actual question text
    question = Column(Text, nullable=False)
    
    # Expected concepts for evaluation
    expected_concepts = Column(ARRAY(Text), nullable=False, default=list)
    
    # Evaluation rubric (weights for different dimensions)
    evaluation_rubric = Column(JSON, nullable=True)
    
    # Active/inactive status for soft deletion
    is_active = Column(Boolean, nullable=False, default=True, index=True)
    
    # Version for updates
    version = Column(Integer, nullable=False, default=1)
    
    # Source metadata
    source = Column(String(50), nullable=True)  # "seed", "import", "manual"
    author = Column(String(100), nullable=True)
    
    # Version control and review tracking
    version_num = Column(Integer, nullable=False, default=1)
    last_reviewed = Column(DateTime(timezone=True), nullable=True)
    time_sensitive = Column(Boolean, nullable=False, default=False)
    review_status = Column(Enum("draft", "reviewed", "approved", "deprecated", name="review_status_enum"), nullable=False, default="draft")
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now(), server_default=func.now())


class QuestionBankImportLog(Base):
    """Tracks question bank import operations for auditability."""
    __tablename__ = "question_bank_import_logs"
    __table_args__ = {"extend_existing": True}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    source_file = Column(String(255), nullable=False)
    total_questions = Column(Integer, nullable=False, default=0)
    imported_count = Column(Integer, nullable=False, default=0)
    skipped_count = Column(Integer, nullable=False, default=0)
    error_count = Column(Integer, nullable=False, default=0)
    errors = Column(JSON, nullable=True)
    status = Column(String(30), nullable=False, default="PENDING")  # PENDING, COMPLETED, FAILED
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    completed_at = Column(DateTime(timezone=True), nullable=True)


class CandidateQuestionHistory(Base):
    """Tracks which questions a candidate has seen to prevent repetition."""
    __tablename__ = "candidate_question_history"
    __table_args__ = (
        Index("idx_cqh_candidate_question", "candidate_id", "question_bank_question_id", unique=True),
        Index("idx_cqh_candidate", "candidate_id"),
        {"extend_existing": True},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    candidate_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    question_bank_question_id = Column(UUID(as_uuid=True), ForeignKey("question_bank_questions.id", ondelete="CASCADE"), nullable=False, index=True)
    session_id = Column(UUID(as_uuid=True), ForeignKey("interview_sessions.id", ondelete="SET NULL"), nullable=True)
    asked_at = Column(DateTime(timezone=True), server_default=func.now())
    was_evaluated = Column(Boolean, nullable=False, default=False)
    score = Column(Integer, nullable=True)  # 0-100

