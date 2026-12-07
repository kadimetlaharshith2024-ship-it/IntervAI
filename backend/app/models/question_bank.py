import uuid
from datetime import datetime
from sqlalchemy import Column, String, Text, Integer, DateTime, ForeignKey, Index, JSON, ARRAY, Boolean, func, Enum, BigInteger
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
    
    # Skill coverage tracking fields
    usage_count = Column(Integer, nullable=False, default=0)
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    usage_by_session = Column(JSON, nullable=True, default=list)  # Track which sessions used this question
    quality_score = Column(Integer, nullable=True)  # Quality rating 1-5
    
    # Skill coverage tracking
    coverage_skill = Column(String(100), nullable=True)  # Which skill this question covers
    coverage_topic = Column(String(100), nullable=True)  # Which topic within the skill
    coverage_difficulty = Column(Integer, nullable=True)  # Difficulty level for coverage purposes
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now(), server_default=func.now())
    
    # Relationships
    usage_history = relationship("QuestionUsageHistory", back_populates="question", lazy="dynamic")


class QuestionUsageHistory(Base):
    """Tracks when and how questions are used in interviews."""
    __tablename__ = "question_usage_history"
    __table_args__ = (
        Index("idx_quh_question_session", "question_id", "session_id"),
        Index("idx_quh_skill_date", "skill", "created_at"),
        {"extend_existing": True},
    )
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    question_id = Column(UUID(as_uuid=True), ForeignKey("question_bank_questions.id", ondelete="CASCADE"), nullable=False, index=True)
    session_id = Column(UUID(as_uuid=True), ForeignKey("interview_sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    skill = Column(String(100), nullable=False, index=True)
    topic = Column(String(100), nullable=True)
    difficulty_level = Column(Integer, nullable=False)
    
    # Usage context
    session_type = Column(String(50), nullable=True)  # "interview", "practice", "mock"
    was_evaluated = Column(Boolean, nullable=False, default=False)
    score = Column(Integer, nullable=True)  # Score if evaluated
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    # Relationship
    question = relationship("QuestionBankQuestion", back_populates="usage_history")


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


class SkillCoverage(Base):
    """Tracks coverage statistics for each skill/difficulty/topic combination."""
    __tablename__ = "skill_coverage"
    __table_args__ = (
        Index("idx_sc_skill_difficulty", "skill", "difficulty_level"),
        Index("idx_sc_skill_topic", "skill", "topic"),
        Index("idx_sc_unique", "skill", "topic", "difficulty_level", unique=True),
        {"extend_existing": True},
    )
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    skill = Column(String(100), nullable=False, index=True)
    topic = Column(String(100), nullable=True, index=True)
    difficulty_level = Column(Integer, nullable=False, index=True)
    
    # Coverage statistics
    total_questions = Column(Integer, nullable=False, default=0)
    active_questions = Column(Integer, nullable=False, default=0)
    used_questions = Column(Integer, nullable=False, default=0)
    avg_quality_score = Column(Integer, nullable=True)
    
    # Coverage status
    is_sufficient = Column(Boolean, nullable=False, default=False)
    min_required = Column(Integer, nullable=False, default=5)
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now(), server_default=func.now())


class SkillCoverageHistory(Base):
    """Historical tracking of skill coverage changes."""
    __tablename__ = "skill_coverage_history"
    __table_args__ = (
        Index("idx_sch_skill_date", "skill", "created_at"),
        {"extend_existing": True},
    )
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    skill = Column(String(100), nullable=False, index=True)
    topic = Column(String(100), nullable=True, index=True)
    difficulty_level = Column(Integer, nullable=False)
    
    # Change details
    change_type = Column(String(50), nullable=False)  # "created", "updated", "deleted", "used"
    old_total = Column(Integer, nullable=True)
    new_total = Column(Integer, nullable=True)
    change_reason = Column(String(255), nullable=True)
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class QuestionUsageHistory(Base):
    """Tracks when and how questions are used in interviews."""
    __tablename__ = "question_usage_history"
    __table_args__ = (
        Index("idx_quh_question_session", "question_id", "session_id"),
        Index("idx_quh_skill_date", "skill", "created_at"),
        {"extend_existing": True},
    )
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    question_id = Column(UUID(as_uuid=True), ForeignKey("question_bank_questions.id", ondelete="CASCADE"), nullable=False, index=True)
    session_id = Column(UUID(as_uuid=True), ForeignKey("interview_sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    skill = Column(String(100), nullable=False, index=True)
    topic = Column(String(100), nullable=True)
    difficulty_level = Column(Integer, nullable=False)
    
    # Usage context
    session_type = Column(String(50), nullable=True)  # "interview", "practice", "mock"
    was_evaluated = Column(Boolean, nullable=False, default=False)
    score = Column(Integer, nullable=True)  # Score if evaluated
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    # Relationship
    question = relationship("QuestionBankQuestion", back_populates="usage_history")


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

