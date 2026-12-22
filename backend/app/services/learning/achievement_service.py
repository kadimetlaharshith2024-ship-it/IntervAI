"""Comparable improvement achievement evaluator (`Weakness Conqueror`)."""

import logging
from typing import Any, Dict, List
from uuid import UUID

from sqlalchemy import and_
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core.canonicalizer import resolve_skill_record
from app.core.config import settings
from app.models.interview import InterviewSession
from app.models.learning import DailyLearningTask, UserWeakness
from app.services.learning.gamification_service import get_gamification_service
from app.services.learning.weakness_service import _select_latest_evaluated_answers

logger = logging.getLogger(__name__)


class AchievementService:
    """Awards Weakness Conqueror badges only on strictly comparable interview gains."""

    def __init__(self, db: Session):
        self.db = db

    def evaluate_improvements_for_session(self, session_id: UUID) -> Dict[str, Any]:
        """Check comparable score gains after COMPLETED interviews and credit badges idempotently."""
        session = (
            self.db.query(InterviewSession)
            .filter(InterviewSession.id == session_id)
            .first()
        )
        if session is None or not session.user_id:
            return {"success": False, "skipped": True, "awarded": []}
        if session.status != "COMPLETED":
            return {"success": False, "skipped": True, "awarded": []}

        state = dict(session.session_state or {})
        if state.get("improvements_evaluated"):
            return {"success": False, "skipped": True, "awarded": []}

        answers = _select_latest_evaluated_answers(self.db, session_id)
        min_eval = getattr(settings, "MIN_EVALUATED_ANSWERS_FOR_LEVEL_UPDATE", 4)
        if len(answers) < min_eval:
            return {"success": False, "skipped": True, "awarded": []}

        improved_cutoff = getattr(settings, "LEARNING_IMPROVED_SCORE", 75.0)
        weak_cutoff = getattr(settings, "LEARNING_WEAKNESS_THRESHOLD", 65.0)
        min_gain = getattr(settings, "LEARNING_MIN_SCORE_GAIN", 20.0)
        min_tasks = getattr(settings, "LEARNING_MIN_TASKS_FOR_BADGE", 2)
        bonus_exp = getattr(settings, "EXP_IMPROVEMENT_BADGE", 150)

        best_by_skill: Dict[int, Dict[str, Any]] = {}
        for ans in answers:
            q = ans.question
            if q is None or not q.target_entity:
                continue
            details = q.validation_details if isinstance(q.validation_details, dict) else {}
            if details.get("widened_fallback"):
                continue

            skill = resolve_skill_record(self.db, q.target_entity)
            if skill is None:
                continue

            score = float(ans.overall_score)
            diff = int(q.difficulty or 2)
            prev = best_by_skill.get(skill.id)
            if prev is None or (diff, score) > (prev["difficulty"], prev["score"]):
                best_by_skill[skill.id] = {
                    "skill": skill,
                    "score": score,
                    "difficulty": diff,
                }

        gamification = get_gamification_service(self.db)
        awarded_list: List[Dict[str, Any]] = []

        for skill_id, obs in best_by_skill.items():
            if obs["score"] < improved_cutoff:
                continue

            # Verify completed learning task count on this canonical skill_id
            completed_tasks = (
                self.db.query(DailyLearningTask)
                .filter(
                    and_(
                        DailyLearningTask.user_id == session.user_id,
                        DailyLearningTask.skill_id == skill_id,
                        DailyLearningTask.status == "COMPLETED",
                    )
                )
                .count()
            )
            if completed_tasks < min_tasks:
                continue

            weaknesses = (
                self.db.query(UserWeakness)
                .filter(
                    and_(
                        UserWeakness.user_id == session.user_id,
                        UserWeakness.skill_id == skill_id,
                        UserWeakness.baseline_score < weak_cutoff,
                    )
                )
                .all()
            )

            eligible_baseline = None
            for wk in weaknesses:
                if wk.source_session_id == session.id:
                    continue
                if obs["difficulty"] >= (wk.baseline_difficulty or 1) and (
                    obs["score"] - float(wk.baseline_score)
                ) >= min_gain:
                    eligible_baseline = wk
                    break

            if eligible_baseline is None:
                continue

            skill = obs["skill"]
            skill_label = skill.display_name or skill.canonical_name
            badge, newly_created, credited_exp = gamification.credit_custom_badge(
                user_id=session.user_id,
                badge_code="WEAKNESS_CONQUEROR",
                badge_name=f"{skill_label} Conqueror",
                category="IMPROVEMENT",
                context_key=f"skill:{skill_id}",
                bonus_exp=bonus_exp,
                metadata_json={
                    "skill_id": skill_id,
                    "skill_name": skill_label,
                    "baseline_score": eligible_baseline.baseline_score,
                    "new_score": obs["score"],
                    "baseline_difficulty": eligible_baseline.baseline_difficulty,
                    "new_difficulty": obs["difficulty"],
                    "completed_tasks": completed_tasks,
                    "session_id": str(session.id),
                },
            )
            if newly_created and badge is not None:
                awarded_list.append(
                    {
                        "badge_id": str(badge.id),
                        "badge_code": badge.badge_code,
                        "badge_name": badge.badge_name,
                        "exp_awarded": credited_exp,
                    }
                )

        state["improvements_evaluated"] = True
        session.session_state = state
        flag_modified(session, "session_state")
        self.db.commit()

        return {"success": True, "awarded": awarded_list}


def get_achievement_service(db: Session) -> AchievementService:
    """Factory returning an AchievementService bound to a database session."""
    return AchievementService(db)
