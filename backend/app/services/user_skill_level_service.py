"""
User Skill Level Service

Manages per-user, per-skill ability levels (1-5) with EWMA-based updates.
Handles interview-level adaptation across sessions (not per-question).
"""
import logging
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any, Tuple
from uuid import UUID
from sqlalchemy.orm import Session
from sqlalchemy import and_
from sqlalchemy.orm.attributes import flag_modified

from app.models.user import User
from app.models.skill import Skill, UserSkillLevel
from app.models.interview import InterviewSession, InterviewAnswer
from app.models.resume import Resume
from app.core.config import settings

logger = logging.getLogger(__name__)


class UserSkillLevelService:
    """
    Service for managing user skill levels across interviews.
    
    Key concepts:
    - Per-user, per-skill level (1-5) for skills phase (Q1-3)
    - Overall level for project questions phase (Q4-6)
    - EWMA (Exponentially Weighted Moving Average) of recent scores
    - One level step max per interview
    - Guards for abandoned/failed evaluations
    """
    
    # EWMA alpha parameter (weight for latest score)
    EWMA_ALPHA = 0.3

    # Score to level mapping thresholds (0-100 scale, spec O2)
    LEVEL_THRESHOLDS = {
        1: (0, 35),      # 0-34
        2: (35, 55),     # 35-54
        3: (55, 70),     # 55-69
        4: (70, 85),     # 70-84
        5: (85, 100),    # 85-100
    }

    # Minimum evaluated answers required for a valid level update (spec O3)
    MIN_EVALUATED_ANSWERS = 4

    # Minimum answers required for level update on early end (ENDED sessions)
    MIN_EVALUATED_ANSWERS_EARLY_END = 4
    
    def __init__(self, db: Session):
        self.db = db
    
    def get_user_skill_level(self, user_id: UUID, skill_id: int) -> UserSkillLevel:
        """Get or create user skill level record."""
        level = self.db.query(UserSkillLevel).filter(
            and_(
                UserSkillLevel.user_id == user_id,
                UserSkillLevel.skill_id == skill_id
            )
        ).first()
        
        if not level:
            level = UserSkillLevel(
                user_id=user_id,
                skill_id=skill_id,
                level=2,  # Default level
                overall_level=None,
                interviews_count=0,
            )
            self.db.add(level)
            self.db.commit()
            self.db.refresh(level)
        
        return level
    
    def get_user_overall_level(self, user_id: UUID) -> Optional[int]:
        """Get user's overall level for project questions."""
        # Get the most recent overall_level from any skill record
        level = self.db.query(UserSkillLevel).filter(
            and_(
                UserSkillLevel.user_id == user_id,
                UserSkillLevel.overall_level.isnot(None)
            )
        ).order_by(UserSkillLevel.updated_at.desc()).first()
        
        return level.overall_level if level else None
    
    def get_all_user_skill_levels(self, user_id: UUID) -> List[UserSkillLevel]:
        """Get all skill levels for a user."""
        return self.db.query(UserSkillLevel).filter(
            UserSkillLevel.user_id == user_id
        ).all()
    
    def _score_to_level(self, score: float) -> int:
        """Map a score (0-100) to a level (1-5) using configured O2 thresholds."""
        if score < 35:
            return 1
        if score < 55:
            return 2
        if score < 70:
            return 3
        if score < 85:
            return 4
        return 5

    def _calculate_next_level_with_hysteresis(self, current_level: int, ewma_score: float) -> int:
        """Move at most one level up/down with a hysteresis margin to avoid boundary flapping."""
        margin = getattr(settings, "LEVEL_HYSTERESIS_MARGIN", 3.0)
        low_bound, high_bound = self.LEVEL_THRESHOLDS.get(current_level, (35, 55))

        if current_level < 5 and ewma_score >= high_bound + margin:
            return current_level + 1
        if current_level > 1 and ewma_score < low_bound - margin:
            return current_level - 1
        return current_level

    def _calculate_ewma(self, current_ewma: Optional[float], new_score: float) -> float:
        """Calculate Exponentially Weighted Moving Average (initialized from first real score)."""
        alpha = getattr(settings, "EWMA_ALPHA", self.EWMA_ALPHA)
        if current_ewma is None:
            return new_score
        return alpha * new_score + (1 - alpha) * current_ewma
    
    def _should_update_session(self, session: InterviewSession) -> Tuple[bool, str]:
        """
        Check if session should trigger a level update.
        Returns (should_update, reason_if_not).
        """
        # Guard 1: Session must be COMPLETED or ENDED
        if session.status not in ["COMPLETED", "ENDED"]:
            return False, f"Session status is {session.status}, not COMPLETED or ENDED"
        
        # Guard 2: Must have overall_score
        if session.overall_score is None:
            return False, "No overall score available"
        
        # Guard 3: Not abandoned (has end_reason other than abandonment)
        end_reason = (session.session_state or {}).get("end_reason")
        if end_reason in ["ABANDONED", "TIMEOUT", "ERROR", "FAILED"]:
            return False, f"Session ended with reason: {end_reason}"
        
        # Guard 4: Must have enough evaluated answers
        evaluated_count = self.db.query(InterviewAnswer).filter(
            and_(
                InterviewAnswer.session_id == session.id,
                InterviewAnswer.status == "EVALUATED",
                InterviewAnswer.overall_score.isnot(None)
            )
        ).count()
        
        min_required = getattr(
            settings,
            "MIN_EVALUATED_ANSWERS_FOR_LEVEL_UPDATE" if session.status == "COMPLETED" else "MIN_EVALUATED_ANSWERS_EARLY_END",
            self.MIN_EVALUATED_ANSWERS if session.status == "COMPLETED" else self.MIN_EVALUATED_ANSWERS_EARLY_END,
        )
        
        if evaluated_count < min_required:
            return False, f"Only {evaluated_count} evaluated answers (minimum {min_required} for {session.status})"
        
        # Guard 5: Not already processed (idempotency)
        state = session.session_state or {}
        if state.get("levels_updated", False):
            return False, "Levels already updated for this session"
        
        return True, ""
    
    def update_levels_from_session(self, session_id: UUID) -> Dict[str, Any]:
        """
        Update user skill levels from a completed interview session.
        Runs ONCE per session, idempotent on retries.
        """
        session = self.db.query(InterviewSession).filter(
            InterviewSession.id == session_id
        ).first()
        
        if not session:
            return {"success": False, "error": "Session not found"}
        
        # Check if user exists
        if not session.user_id:
            return {"success": False, "error": "Session has no user_id"}
        
        # Check guards
        should_update, reason = self._should_update_session(session)
        if not should_update:
            logger.info(f"Skipping level update for session {session_id}: {reason}")
            return {"success": False, "skipped": True, "reason": reason}
        
        user_id = session.user_id
        overall_score = session.overall_score
        
        # Get skills tested in this session
        answers = self.db.query(InterviewAnswer).filter(
            and_(
                InterviewAnswer.session_id == session_id,
                InterviewAnswer.status == "EVALUATED",
                InterviewAnswer.overall_score.isnot(None)
            )
        ).all()
        
         # Get skill levels for tested skills
        skill_scores: Dict[int, List[float]] = {}
        from sqlalchemy import func
        for ans in answers:
            question = ans.question
            if question and question.target_entity:
                # Try to find the skill (case-insensitive)
                skill = self.db.query(Skill).filter(
                    func.lower(Skill.canonical_name) == question.target_entity.lower()
                ).first()
                if skill:
                    if skill.id not in skill_scores:
                        skill_scores[skill.id] = []
                    skill_scores[skill.id].append(ans.overall_score)
        
        # Update per-skill levels
        updated_skills = []
        for skill_id, scores in skill_scores.items():
            avg_score = sum(scores) / len(scores)
            level_record = self.get_user_skill_level(user_id, skill_id)
            
            # Calculate new EWMA and apply hysteresis + max 1-step change
            new_ewma = self._calculate_ewma(level_record.ewma_score, avg_score)
            old_level = level_record.level
            new_level = self._calculate_next_level_with_hysteresis(old_level, new_ewma)
            
            # Update record
            level_record.level = new_level
            level_record.last_score = avg_score
            level_record.ewma_score = new_ewma
            level_record.interviews_count += 1
            level_record.updated_at = datetime.now(timezone.utc)
            
            updated_skills.append({
                "skill_id": skill_id,
                "old_level": old_level,
                "new_level": new_level,
                "avg_score": round(avg_score, 1),
                "ewma_score": round(new_ewma, 1),
            })
        
        # Update overall level (for project questions)
        overall_level_record = self.db.query(UserSkillLevel).filter(
            and_(
                UserSkillLevel.user_id == user_id,
                UserSkillLevel.overall_level.isnot(None)
            )
        ).order_by(UserSkillLevel.updated_at.desc()).first()
        
        if not overall_level_record:
            # Create a new record for overall level if none exists
            # Use the first skill as a placeholder (the skill doesn't matter for overall level)
            first_skill = self.db.query(Skill).first()
            skill_id = first_skill.id if first_skill else 1
            overall_level_record = self.get_user_skill_level(user_id, skill_id)
        
        old_overall = overall_level_record.overall_level or 2
        current_overall_ewma = overall_level_record.overall_ewma_score
        new_overall_ewma = self._calculate_ewma(current_overall_ewma, overall_score)
        new_overall_level = self._calculate_next_level_with_hysteresis(old_overall, new_overall_ewma)
        
        overall_level_record.overall_level = new_overall_level
        overall_level_record.last_score = overall_score
        overall_level_record.overall_ewma_score = new_overall_ewma
        overall_level_record.updated_at = datetime.now(timezone.utc)
        
        # Mark session as processed (idempotency)
        state = dict(session.session_state or {})
        state["levels_updated"] = True
        state["levels_updated_at"] = datetime.now(timezone.utc).isoformat()
        session.session_state = state
        flag_modified(session, "session_state")
        
        self.db.commit()
        
        logger.info(f"Updated levels for user {user_id} from session {session_id}: "
                   f"skills={len(updated_skills)}, overall={old_overall}->{new_overall_level}")
        
        return {
            "success": True,
            "user_id": str(user_id),
            "overall_level": {"old": old_overall, "new": new_overall_level, "score": overall_score},
            "skills": updated_skills,
        }
    
    def get_session_start_levels(
        self,
        user_id: UUID,
        resume_id: UUID
    ) -> Dict[str, Any]:
        """
        Get levels for session start.
        Returns per-skill levels for Q1-3 and overall level for Q4-6.
        """
        from app.models.skill import ResumeSkill
        # Get resume skills
        resume_skills = self.db.query(Skill).join(
            ResumeSkill, Skill.id == ResumeSkill.skill_id
        ).filter(
            ResumeSkill.resume_id == resume_id
        ).all()
        
        skill_levels = {}
        for skill in resume_skills:
            level_record = self.get_user_skill_level(user_id, skill.id)
            skill_levels[skill.canonical_name] = level_record.level
        
        # Get overall level
        overall_level = self.get_user_overall_level(user_id)
        if overall_level is None:
            # Default from experience level if known, else 2
            overall_level = 2
        
        return {
            "skill_levels": skill_levels,
            "overall_level": overall_level,
        }
    
    def calculate_q1_q3_difficulties(self, base_level: int, count: int = 3) -> List[int]:
        """
        Calculate Q1-3 difficulties with ramp around base level.
        Default: base-1, base, base+1 (clipped to 1-5).
        """
        difficulties = []
        for i in range(count):
            diff = base_level - 1 + i  # base-1, base, base+1
            diff = max(1, min(5, diff))  # Clip to 1-5
            difficulties.append(diff)
        return difficulties
    
    def calculate_q4_q6_difficulties(self, overall_level: int, count: int = 3) -> List[int]:
        """
        Calculate Q4-6 difficulties at overall level.
        All at overall level (clipped to 1-5).
        """
        diff = max(1, min(5, overall_level))
        return [diff] * count


# Module-level instance (created lazily)
# _user_skill_level_service: Optional[UserSkillLevelService] = None

def get_user_skill_level_service(db: Session) -> UserSkillLevelService:
    """Get or create the user skill level service instance."""
    # Create a new instance each time to avoid session binding issues
    return UserSkillLevelService(db)