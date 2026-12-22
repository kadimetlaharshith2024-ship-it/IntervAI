"""Learning Plan & Daily Micro-Task Endpoints (Module L3)."""

from datetime import datetime, timezone
import logging
from typing import Dict, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.learning import (
    DailyLearningTask,
    LearningTaskAttempt,
    UserLearningProfile,
    UserWeakness,
)
from app.models.skill import Skill
from app.models.user import User
from app.schemas.learning import (
    LearningPlanResponse,
    LearningTaskSubmitRequest,
    LearningTaskSubmitResponse,
    LearningTaskSummary,
    LearningWeaknessSummary,
    StreakSummary,
    TodayLearningTaskResponse,
)
from app.services.learning.task_evaluator import task_evaluator

logger = logging.getLogger(__name__)

router = APIRouter()


def _to_task_summary(task: DailyLearningTask, skill_name: str) -> LearningTaskSummary:
    return LearningTaskSummary(
        id=task.id,
        weakness_id=task.weakness_id,
        skill_id=task.skill_id,
        skill_name=skill_name,
        queue_position=task.queue_position,
        step_index=task.step_index,
        task_family=task.task_family,
        subtopic_key=task.subtopic_key,
        difficulty=task.difficulty,
        source=task.source,
        title=task.title,
        concept_brief=task.concept_brief,
        prompt_text=task.prompt_text,
        expected_key_points=list(task.expected_key_points or []),
        status=task.status,
        attempts_count=task.attempts_count or 0,
        last_attempt_score=task.last_attempt_score,
        completed_at=task.completed_at,
    )


def _skill_name_map(db: Session, skill_ids: List[int]) -> Dict[int, str]:
    if not skill_ids:
        return {}
    rows = db.query(Skill).filter(Skill.id.in_(set(skill_ids))).all()
    return {s.id: (s.display_name or s.canonical_name) for s in rows}


def _head_task(db: Session, user_id: UUID) -> Optional[DailyLearningTask]:
    active = (
        db.query(DailyLearningTask)
        .filter(
            DailyLearningTask.user_id == user_id,
            DailyLearningTask.status == "ACTIVE",
        )
        .order_by(DailyLearningTask.queue_position.asc())
        .first()
    )
    if active is not None:
        return active
    return (
        db.query(DailyLearningTask)
        .filter(
            DailyLearningTask.user_id == user_id,
            DailyLearningTask.status == "PENDING",
        )
        .order_by(DailyLearningTask.queue_position.asc())
        .first()
    )


@router.get("/today", response_model=TodayLearningTaskResponse)
def get_today_learning_task(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Strictly read-only (0 LLM calls): return today's active or next queued task."""
    head = _head_task(db, current_user.id)
    pending_count = (
        db.query(DailyLearningTask)
        .filter(
            DailyLearningTask.user_id == current_user.id,
            DailyLearningTask.status.in_(["ACTIVE", "PENDING"]),
        )
        .count()
    )
    open_weaknesses = (
        db.query(UserWeakness)
        .filter(
            UserWeakness.user_id == current_user.id,
            UserWeakness.status.in_(["OPEN", "IN_PROGRESS"]),
        )
        .count()
    )

    profile = (
        db.query(UserLearningProfile)
        .filter(UserLearningProfile.user_id == current_user.id)
        .first()
    )
    streak_summary = (
        StreakSummary(
            exp_balance=profile.exp_balance,
            current_streak=profile.current_streak,
            longest_streak=profile.longest_streak,
            last_activity_local_date=profile.last_activity_local_date,
            user_timezone=profile.user_timezone,
            auto_streak_protection=profile.auto_streak_protection,
        )
        if profile is not None
        else StreakSummary()
    )

    task_summary = None
    if head is not None:
        names = _skill_name_map(db, [head.skill_id])
        task_summary = _to_task_summary(head, names.get(head.skill_id, "Skill"))

    return TodayLearningTaskResponse(
        has_task=task_summary is not None,
        task=task_summary,
        completed_today=False,
        queue_remaining=pending_count,
        open_weaknesses_count=open_weaknesses,
        streak_summary=streak_summary,
    )


@router.get("/plan", response_model=LearningPlanResponse)
def get_learning_plan(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Strictly read-only (0 LLM calls): return queued roadmap, completed history, and weaknesses."""
    queued = (
        db.query(DailyLearningTask)
        .filter(
            DailyLearningTask.user_id == current_user.id,
            DailyLearningTask.status.in_(["ACTIVE", "PENDING"]),
        )
        .order_by(DailyLearningTask.queue_position.asc())
        .all()
    )
    completed = (
        db.query(DailyLearningTask)
        .filter(
            DailyLearningTask.user_id == current_user.id,
            DailyLearningTask.status == "COMPLETED",
        )
        .order_by(DailyLearningTask.completed_at.desc().nullslast())
        .limit(20)
        .all()
    )
    weaknesses = (
        db.query(UserWeakness)
        .filter(UserWeakness.user_id == current_user.id)
        .order_by(UserWeakness.priority_score.desc(), UserWeakness.updated_at.desc())
        .all()
    )

    all_skill_ids = (
        [t.skill_id for t in queued]
        + [t.skill_id for t in completed]
        + [w.skill_id for w in weaknesses]
    )
    names = _skill_name_map(db, all_skill_ids)

    queued_summaries = [_to_task_summary(t, names.get(t.skill_id, "Skill")) for t in queued]
    completed_summaries = [_to_task_summary(t, names.get(t.skill_id, "Skill")) for t in completed]
    weakness_summaries = [
        LearningWeaknessSummary(
            id=w.id,
            skill_id=w.skill_id,
            skill_name=names.get(w.skill_id, "Skill"),
            subtopic_key=w.subtopic_key,
            subtopic_display=w.subtopic_display,
            severity_score=w.severity_score,
            priority_score=w.priority_score,
            occurrence_count=w.occurrence_count,
            status=w.status,
            identified_gaps=list(w.identified_gaps or []),
        )
        for w in weaknesses
    ]

    return LearningPlanResponse(
        active_or_next=queued_summaries[0] if queued_summaries else None,
        pending_tasks=queued_summaries,
        completed_recent=completed_summaries,
        weaknesses=weakness_summaries,
    )


@router.post("/tasks/{task_id}/submit", response_model=LearningTaskSubmitResponse)
def submit_learning_task(
    task_id: UUID,
    payload: LearningTaskSubmitRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Verify student's daily task explanation and transition task atomically (D10/D11)."""
    # 1. Idempotent replay check before mutating or re-scoring
    existing_attempt = (
        db.query(LearningTaskAttempt)
        .filter(
            LearningTaskAttempt.user_id == current_user.id,
            LearningTaskAttempt.idempotency_key == payload.idempotency_key,
        )
        .first()
    )
    if existing_attempt is not None:
        task_row = db.query(DailyLearningTask).filter(DailyLearningTask.id == existing_attempt.task_id).first()
        profile = db.query(UserLearningProfile).filter(UserLearningProfile.user_id == current_user.id).first()
        return LearningTaskSubmitResponse(
            task_id=existing_attempt.task_id,
            attempt_id=existing_attempt.id,
            score=existing_attempt.score,
            passed=existing_attempt.passed,
            task_status=task_row.status if task_row else "COMPLETED",
            feedback=existing_attempt.feedback,
            missing_points=list(existing_attempt.missing_points or []),
            idempotent_replay=True,
            exp_awarded=0,
            current_streak=profile.current_streak if profile else 0,
            exp_balance=profile.exp_balance if profile else 0,
        )

    task = (
        db.query(DailyLearningTask)
        .filter(
            DailyLearningTask.id == task_id,
            DailyLearningTask.user_id == current_user.id,
        )
        .first()
    )
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Learning task not found")

    if task.status in ("CANCELLED", "COMPLETED"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot submit response for task in status '{task.status}'",
        )

    eval_result = task_evaluator.evaluate_response(task, payload.user_response)
    now_utc = datetime.now(timezone.utc)
    next_attempt_num = (task.attempts_count or 0) + 1

    try:
        attempt = LearningTaskAttempt(
            task_id=task.id,
            user_id=current_user.id,
            attempt_number=next_attempt_num,
            user_response=payload.user_response.strip(),
            score=eval_result["score"],
            passed=eval_result["passed"],
            feedback=eval_result["feedback"],
            missing_points=eval_result["missing_points"],
            evaluator_provider=eval_result["evaluator_provider"],
            idempotency_key=payload.idempotency_key,
        )
        db.add(attempt)

        task.attempts_count = next_attempt_num
        task.last_attempt_score = eval_result["score"]
        task.updated_at = now_utc

        if eval_result["passed"]:
            task.status = "COMPLETED"
            task.completed_at = now_utc
            task.idempotency_key = payload.idempotency_key
            if task.weakness_id is not None:
                weakness = db.query(UserWeakness).filter(UserWeakness.id == task.weakness_id).first()
                if weakness is not None:
                    weakness.last_practiced_at = now_utc
                    if weakness.status == "OPEN":
                        weakness.status = "IN_PROGRESS"
        else:
            task.status = "ACTIVE"

        db.commit()
        db.refresh(attempt)
    except Exception as exc:
        db.rollback()
        logger.error(f"Database persistence failed while submitting learning task {task_id}: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail="Database persistence failure while saving task attempt")

    profile = db.query(UserLearningProfile).filter(UserLearningProfile.user_id == current_user.id).first()
    return LearningTaskSubmitResponse(
        task_id=task.id,
        attempt_id=attempt.id,
        score=attempt.score,
        passed=attempt.passed,
        task_status=task.status,
        feedback=attempt.feedback,
        missing_points=list(attempt.missing_points or []),
        idempotent_replay=False,
        exp_awarded=0,
        current_streak=profile.current_streak if profile else 0,
        exp_balance=profile.exp_balance if profile else 0,
    )
