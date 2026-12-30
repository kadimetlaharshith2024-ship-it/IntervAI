import uuid
import sqlalchemy as sa
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.core.database import Base


class UserLearningProfile(Base):
    """Stores per-user EXP balance, streak counters, and timezone preferences."""

    __tablename__ = "user_learning_profiles"
    __table_args__ = (
        CheckConstraint("exp_balance >= 0", name="ck_user_learning_profiles_exp_non_negative"),
        CheckConstraint("streak_points >= 0", name="ck_user_learning_profiles_sp_non_negative"),
        CheckConstraint("current_streak >= 0", name="ck_user_learning_profiles_streak_non_negative"),
        {"extend_existing": True},
    )

    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    exp_balance = Column(Integer, nullable=False, default=0, server_default="0")
    streak_points = Column(Integer, nullable=False, default=0, server_default="0")
    current_streak = Column(Integer, nullable=False, default=0, server_default="0")
    longest_streak = Column(Integer, nullable=False, default=0, server_default="0")
    streak_cycle_id = Column(Integer, nullable=False, default=1, server_default="1")
    recoverable_streak = Column(Integer, nullable=False, default=0, server_default="0")
    recoverable_missed_date = Column(Date, nullable=True)
    last_activity_local_date = Column(Date, nullable=True)
    user_timezone = Column(String(64), nullable=False, default="Asia/Kolkata", server_default="Asia/Kolkata")
    auto_streak_protection = Column(Boolean, nullable=False, default=True, server_default=sa.text("true"))
    roadmap_displayed_days = Column(Integer, nullable=False, default=100, server_default="100")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    user = relationship("User", back_populates="learning_profile")


class UserWeakness(Base):
    """Canonical per-user skill/subtopic weaknesses identified from COMPLETED interviews."""

    __tablename__ = "user_weaknesses"
    __table_args__ = (
        UniqueConstraint("user_id", "skill_id", "subtopic_key", name="uq_user_weaknesses_user_skill_subtopic"),
        Index("ix_user_weaknesses_user_status_priority", "user_id", "status", "priority_score"),
        {"extend_existing": True},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    skill_id = Column(Integer, ForeignKey("skills.id", ondelete="CASCADE"), nullable=False, index=True)
    subtopic_key = Column(String(100), nullable=False)
    subtopic_display = Column(String(120), nullable=False)
    source_session_id = Column(UUID(as_uuid=True), ForeignKey("interview_sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    last_source_session_id = Column(UUID(as_uuid=True), ForeignKey("interview_sessions.id", ondelete="SET NULL"), nullable=True)
    baseline_difficulty = Column(Integer, nullable=False, default=2, server_default="2")
    baseline_score = Column(Float, nullable=False)
    latest_score = Column(Float, nullable=False)
    severity_score = Column(Float, nullable=False)
    priority_score = Column(Float, nullable=False)
    identified_gaps = Column(JSON, nullable=False, default=list)
    occurrence_count = Column(Integer, nullable=False, default=1, server_default="1")
    status = Column(String(30), nullable=False, default="OPEN", server_default="OPEN")
    generation_status = Column(String(20), nullable=False, default="PENDING", server_default="PENDING")
    last_practiced_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    user = relationship("User", back_populates="weaknesses")
    skill = relationship("Skill")
    tasks = relationship("DailyLearningTask", back_populates="weakness")


class DailyLearningTask(Base):
    """Ordered 3-5 minute micro-learning tasks rotating across skills and task families."""

    __tablename__ = "daily_learning_tasks"
    __table_args__ = (
        Index("ix_learning_tasks_user_status_pos", "user_id", "status", "queue_position"),
        Index("ix_learning_tasks_user_skill_family", "user_id", "skill_id", "task_family", "completed_at"),
        Index("ix_learning_tasks_user_hash", "user_id", "normalized_hash"),
        Index(
            "ix_learning_tasks_user_idem",
            "user_id",
            "idempotency_key",
            unique=True,
            postgresql_where=sa.text("idempotency_key IS NOT NULL"),
        ),
        Index(
            "uq_learning_tasks_user_assigned_day",
            "user_id",
            "assigned_day",
            unique=True,
            postgresql_where=sa.text("assigned_day IS NOT NULL"),
        ),
        {"extend_existing": True},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    weakness_id = Column(UUID(as_uuid=True), ForeignKey("user_weaknesses.id", ondelete="SET NULL"), nullable=True)
    skill_id = Column(Integer, ForeignKey("skills.id", ondelete="CASCADE"), nullable=False)
    queue_position = Column(Integer, nullable=False)
    assigned_day = Column(Integer, nullable=True)
    step_index = Column(Integer, nullable=False, default=1, server_default="1")
    task_family = Column(String(50), nullable=False)
    task_type = Column(String(50), nullable=False, default="mcq_micro_lesson", server_default="mcq_micro_lesson")
    subtopic_key = Column(String(100), nullable=False)
    target_project = Column(String(150), nullable=True)
    difficulty = Column(Integer, nullable=False, default=2, server_default="2")
    source = Column(String(20), nullable=False, default="baseline", server_default="baseline")
    source_question_id = Column(UUID(as_uuid=True), nullable=True)
    slot_status = Column(String(20), nullable=False, default="READY", server_default="READY")
    content_status = Column(String(30), nullable=False, default="PENDING", server_default="PENDING")
    version = Column(Integer, nullable=False, default=1, server_default="1")
    title = Column(String(200), nullable=False)
    # Teaching content: 2-paragraph lesson + 3 MCQs
    teaching_paragraph_1 = Column(Text, nullable=False, default="")
    teaching_paragraph_2 = Column(Text, nullable=False, default="")
    mcq_questions = Column(JSON, nullable=False, default=list)  # [{"question": "...", "options": ["A", "B", "C", "D"], "correct_index": 0, "explanation": "..."}, ...]
    expected_key_points = Column(JSON, nullable=False, default=list)
    normalized_hash = Column(String(64), nullable=False)
    embedding = Column(JSON, nullable=True)
    embedding_model = Column(String(100), nullable=True)
    status = Column(String(20), nullable=False, default="PENDING", server_default="PENDING")
    last_attempt_score = Column(Float, nullable=True)
    attempts_count = Column(Integer, nullable=False, default=0, server_default="0")
    completed_at = Column(DateTime(timezone=True), nullable=True)
    completed_local_date = Column(Date, nullable=True)
    idempotency_key = Column(String(128), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    user = relationship("User", back_populates="learning_tasks")
    weakness = relationship("UserWeakness", back_populates="tasks")
    skill = relationship("Skill")
    attempts = relationship("LearningTaskAttempt", back_populates="task", cascade="all, delete-orphan")


class LearningTaskAttempt(Base):
    """Stores student verification submissions and evaluation feedback for daily tasks."""

    __tablename__ = "learning_task_attempts"
    __table_args__ = (
        Index(
            "ix_task_attempts_user_idem",
            "user_id",
            "idempotency_key",
            unique=True,
            postgresql_where=sa.text("idempotency_key IS NOT NULL"),
        ),
        {"extend_existing": True},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    task_id = Column(UUID(as_uuid=True), ForeignKey("daily_learning_tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    attempt_number = Column(Integer, nullable=False, default=1, server_default="1")
    user_response = Column(Text, nullable=False)
    mcq_answers = Column(JSON, nullable=True)  # [{"question_index": 0, "selected_option": 1}, ...]
    score = Column(Float, nullable=False)
    passed = Column(Boolean, nullable=False, default=False, server_default=sa.text("false"))
    feedback = Column(Text, nullable=False, default="")
    missing_points = Column(JSON, nullable=False, default=list)
    evaluator_provider = Column(String(50), nullable=True)
    idempotency_key = Column(String(128), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    task = relationship("DailyLearningTask", back_populates="attempts")
    user = relationship("User")


class ExpTransaction(Base):
    """Immutable append-only EXP ledger preventing double-credits and negative balances."""

    __tablename__ = "exp_transactions"
    __table_args__ = (
        CheckConstraint("balance_after >= 0", name="ck_exp_transactions_balance_non_negative"),
        UniqueConstraint("idempotency_key", name="uq_exp_transactions_idempotency_key"),
        Index("ix_exp_transactions_user_created", "user_id", "created_at"),
        {"extend_existing": True},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    delta_exp = Column(Integer, nullable=False)
    balance_after = Column(Integer, nullable=False)
    tx_type = Column(String(40), nullable=False)
    reference_id = Column(String(128), nullable=True)
    idempotency_key = Column(String(128), nullable=False)
    description = Column(Text, nullable=False, default="")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    user = relationship("User", back_populates="exp_transactions")


class LearningDailyActivity(Base):
    """One row per (user, local study date) recording COMPLETED or PROTECTED streak days."""

    __tablename__ = "learning_daily_activity"
    __table_args__ = (
        UniqueConstraint("user_id", "activity_local_date", name="uq_learning_daily_activity_user_date"),
        {"extend_existing": True},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    activity_local_date = Column(Date, nullable=False)
    activity_type = Column(String(20), nullable=False)
    streak_cycle_id = Column(Integer, nullable=False)
    streak_day_number = Column(Integer, nullable=False)
    task_id = Column(UUID(as_uuid=True), ForeignKey("daily_learning_tasks.id", ondelete="SET NULL"), nullable=True)
    exp_delta = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    user = relationship("User", back_populates="daily_activities")
    task = relationship("DailyLearningTask")


class UserBadge(Base):
    """Streak milestone and measurable improvement badges awarded idempotently."""

    __tablename__ = "user_badges"
    __table_args__ = (
        UniqueConstraint("user_id", "badge_code", "context_key", name="uq_user_badges_user_code_context"),
        {"extend_existing": True},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    badge_code = Column(String(80), nullable=False)
    badge_name = Column(String(120), nullable=False)
    category = Column(String(30), nullable=False)
    context_key = Column(String(128), nullable=False)
    metadata_json = Column(JSON, nullable=False, default=dict)
    awarded_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    user = relationship("User", back_populates="badges")


class StreakPointTransaction(Base):
    """Immutable append-only Streak Points ledger for streak gains, EXP conversions, and redemptions."""

    __tablename__ = "streak_point_transactions"
    __table_args__ = (
        CheckConstraint("balance_after >= 0", name="ck_sp_transactions_balance_non_negative"),
        UniqueConstraint("idempotency_key", name="uq_sp_transactions_idempotency_key"),
        Index("ix_sp_transactions_user_created", "user_id", "created_at"),
        {"extend_existing": True},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    delta_sp = Column(Integer, nullable=False)
    balance_after = Column(Integer, nullable=False)
    tx_type = Column(String(40), nullable=False)
    reference_id = Column(String(128), nullable=True)
    idempotency_key = Column(String(128), nullable=False)
    description = Column(Text, nullable=False, default="")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    user = relationship("User")


class RewardRedemption(Base):
    """Records each reward redeemed by a user using Streak Points."""

    __tablename__ = "reward_redemptions"
    __table_args__ = (
        UniqueConstraint("user_id", "reward_code", name="uq_reward_redemptions_user_code"),
        Index("ix_reward_redemptions_user_redeemed", "user_id", "redeemed_at"),
        {"extend_existing": True},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    reward_code = Column(String(80), nullable=False)
    reward_name = Column(String(120), nullable=False)
    reward_type = Column(String(30), nullable=False)
    cost_sp = Column(Integer, nullable=False)
    redeemed_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    user = relationship("User")
