import uuid
from datetime import datetime
from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from app.core.database import Base


class User(Base):
    __tablename__ = "users"
    __table_args__ = {"extend_existing": True}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    full_name = Column(String(255), nullable=False)
    role = Column(String(20), nullable=False, default="student", server_default="student", index=True)

    # Student academic profile used for onboarding and admin shortlisting
    reg_number = Column(String(20), nullable=True, index=True)
    cgpa = Column(Float, nullable=True)
    tenth_percentage = Column(Float, nullable=True)
    twelfth_percentage = Column(Float, nullable=True)
    active_backlogs = Column(Integer, nullable=True)
    profile_completed = Column(Boolean, nullable=False, default=False, server_default="false")

    last_login_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, server_default=func.now(), nullable=False)

    # Ownership relationships
    resumes = relationship("Resume", back_populates="user", cascade="all, delete-orphan")
    interview_sessions = relationship("InterviewSession", back_populates="user", cascade="all, delete-orphan")
    skill_levels = relationship("UserSkillLevel", back_populates="user", cascade="all, delete-orphan")
    learning_profile = relationship("UserLearningProfile", back_populates="user", uselist=False, cascade="all, delete-orphan")
    weaknesses = relationship("UserWeakness", back_populates="user", cascade="all, delete-orphan")
    learning_tasks = relationship("DailyLearningTask", back_populates="user", cascade="all, delete-orphan")
    exp_transactions = relationship("ExpTransaction", back_populates="user", cascade="all, delete-orphan")
    daily_activities = relationship("LearningDailyActivity", back_populates="user", cascade="all, delete-orphan")
    badges = relationship("UserBadge", back_populates="user", cascade="all, delete-orphan")
