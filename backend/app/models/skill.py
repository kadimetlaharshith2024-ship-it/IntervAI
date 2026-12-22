from sqlalchemy import Column, Integer, String, Float, ForeignKey, DateTime
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.core.database import Base

class Skill(Base):
    __tablename__ = "skills"

    id = Column(Integer, primary_key=True, index=True)
    canonical_name = Column(String(100), unique=True, nullable=False, index=True)
    display_name = Column(String(100), nullable=True)
    category = Column(String(50), nullable=True)
    tier = Column(Integer, nullable=False, default=1, server_default="1")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    resumes = relationship("ResumeSkill", back_populates="skill")
    aliases = relationship("SkillAlias", back_populates="skill", cascade="all, delete-orphan")

class SkillAlias(Base):
    __tablename__ = "skill_aliases"

    id = Column(Integer, primary_key=True, index=True)
    alias = Column(String(200), unique=True, nullable=False, index=True)
    skill_id = Column(Integer, ForeignKey("skills.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    skill = relationship("Skill", back_populates="aliases")

class ResumeSkill(Base):
    __tablename__ = "resume_skills"

    resume_id = Column(UUID(as_uuid=True), ForeignKey("resumes.id", ondelete="CASCADE"), primary_key=True)
    skill_id = Column(Integer, ForeignKey("skills.id", ondelete="CASCADE"), primary_key=True)
    extraction_confidence = Column(Float, nullable=False, default=1.0)

    resume = relationship("Resume", back_populates="skills")
    skill = relationship("Skill", back_populates="resumes")

class UserSkillLevel(Base):
    __tablename__ = "user_skill_levels"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    skill_id = Column(Integer, ForeignKey("skills.id", ondelete="CASCADE"), nullable=False, index=True)
    level = Column(Integer, nullable=False, default=2)
    overall_level = Column(Integer, nullable=True)  # For project questions
    last_score = Column(Float, nullable=True)
    ewma_score = Column(Float, nullable=True)  # Exponentially weighted moving average (per-skill)
    overall_ewma_score = Column(Float, nullable=True)  # EWMA for overall level (project questions)
    interviews_count = Column(Integer, nullable=False, default=0)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    user = relationship("User", back_populates="skill_levels")
    skill = relationship("Skill")
