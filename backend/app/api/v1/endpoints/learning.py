"""Learning Plan, Daily Micro-Task & Gamification Endpoints (Modules L3 & L4)."""

from datetime import datetime, timezone
import logging
from typing import Dict, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.interview import InterviewSession
from app.models.learning import (
    DailyLearningTask,
    ExpTransaction,
    LearningDailyActivity,
    LearningTaskAttempt,
    UserBadge,
    UserLearningProfile,
    UserWeakness,
)
from app.models.skill import Skill
from app.models.user import User
from app.schemas.learning import (
    DailyActivitySummary,
    ExpTransactionSummary,
    LearningHistoryResponse,
    LearningPeersResponse,
    LearningPlanResponse,
    LearningPreferencesUpdateRequest,
    LearningTaskSubmitRequest,
    LearningTaskSubmitResponse,
    LearningTaskSummary,
    LearningWeaknessSummary,
    PeerPinSummary,
    SessionLearningSummaryResponse,
    StreakRefillResponse,
    StreakSummary,
    TodayLearningTaskResponse,
    UserBadgeSummary,
)
from app.services.learning.gamification_service import get_gamification_service, resolve_timezone
from app.services.learning.task_evaluator import task_evaluator

logger = logging.getLogger(__name__)

router = APIRouter()


def get_learning_now() -> datetime:
    """Dependency returning current UTC time (overridable in clock-frozen tests)."""
    return datetime.now(timezone.utc)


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


def _to_streak_summary(profile) -> StreakSummary:
    return StreakSummary(
        exp_balance=profile.exp_balance,
        current_streak=profile.current_streak,
        longest_streak=profile.longest_streak,
        streak_cycle_id=profile.streak_cycle_id,
        recoverable_streak=getattr(profile, "recoverable_streak", 0) or 0,
        recoverable_missed_date=getattr(profile, "recoverable_missed_date", None),
        last_activity_local_date=profile.last_activity_local_date,
        user_timezone=profile.user_timezone,
        auto_streak_protection=profile.auto_streak_protection,
    )


def _to_badge_summary(badge: UserBadge) -> UserBadgeSummary:
    return UserBadgeSummary(
        id=badge.id,
        badge_code=badge.badge_code,
        badge_name=badge.badge_name,
        category=badge.category,
        context_key=badge.context_key,
        metadata_json=dict(badge.metadata_json or {}),
        awarded_at=badge.awarded_at,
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
    now_utc: datetime = Depends(get_learning_now),
):
    """Return today's queued micro-task (0 LLM calls) plus idempotent streak rollover state."""
    gamification = get_gamification_service(db)
    sync_info = gamification.sync_streak_state(current_user.id, now_utc=now_utc, commit=True)
    profile = sync_info["profile"]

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

    task_summary = None
    if head is not None:
        names = _skill_name_map(db, [head.skill_id])
        task_summary = _to_task_summary(head, names.get(head.skill_id, "Skill"))

    return TodayLearningTaskResponse(
        has_task=task_summary is not None,
        task=task_summary,
        completed_today=sync_info["completed_today"],
        queue_remaining=pending_count,
        open_weaknesses_count=open_weaknesses,
        protection_notice=sync_info["protection_notice"],
        streak_summary=_to_streak_summary(profile),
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
    now_utc: datetime = Depends(get_learning_now),
):
    """Verify task answer and atomically credit EXP, update streak, and unlock milestones (D10/D11)."""
    gamification = get_gamification_service(db)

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
        sync_info = gamification.sync_streak_state(current_user.id, now_utc=now_utc, commit=False)
        profile = sync_info["profile"]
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
            current_streak=profile.current_streak,
            longest_streak=profile.longest_streak,
            exp_balance=profile.exp_balance,
            protection_notice=sync_info["protection_notice"],
            unlocked_badges=[],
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
    next_attempt_num = (task.attempts_count or 0) + 1
    gamification_outcome = {
        "exp_awarded": 0,
        "exp_balance": 0,
        "current_streak": 0,
        "longest_streak": 0,
        "protection_notice": None,
        "unlocked_badges": [],
    }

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

            gamification_outcome = gamification.record_task_completion(
                current_user.id, task, now_utc=now_utc
            )
        else:
            task.status = "ACTIVE"
            sync_info = gamification.sync_streak_state(current_user.id, now_utc=now_utc, commit=False)
            profile = sync_info["profile"]
            gamification_outcome["exp_balance"] = profile.exp_balance
            gamification_outcome["current_streak"] = profile.current_streak
            gamification_outcome["longest_streak"] = profile.longest_streak
            gamification_outcome["protection_notice"] = sync_info["protection_notice"]

        db.commit()
        db.refresh(attempt)
    except Exception as exc:
        db.rollback()
        logger.error(f"Database persistence failed while submitting learning task {task_id}: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail="Database persistence failure while saving task attempt")

    return LearningTaskSubmitResponse(
        task_id=task.id,
        attempt_id=attempt.id,
        score=attempt.score,
        passed=attempt.passed,
        task_status=task.status,
        feedback=attempt.feedback,
        missing_points=list(attempt.missing_points or []),
        idempotent_replay=False,
        exp_awarded=gamification_outcome["exp_awarded"],
        current_streak=gamification_outcome["current_streak"],
        longest_streak=gamification_outcome["longest_streak"],
        exp_balance=gamification_outcome["exp_balance"],
        protection_notice=gamification_outcome["protection_notice"],
        unlocked_badges=[_to_badge_summary(b) for b in gamification_outcome["unlocked_badges"]],
    )


@router.get("/history", response_model=LearningHistoryResponse)
def get_learning_history(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    now_utc: datetime = Depends(get_learning_now),
):
    """Return EXP ledger, daily streak activity, and earned badges."""
    sync_info = get_gamification_service(db).sync_streak_state(
        current_user.id, now_utc=now_utc, commit=True
    )
    profile = sync_info["profile"]

    tx_rows = (
        db.query(ExpTransaction)
        .filter(ExpTransaction.user_id == current_user.id)
        .order_by(ExpTransaction.created_at.desc())
        .limit(50)
        .all()
    )
    activity_rows = (
        db.query(LearningDailyActivity)
        .filter(LearningDailyActivity.user_id == current_user.id)
        .order_by(LearningDailyActivity.activity_local_date.desc())
        .limit(60)
        .all()
    )
    badge_rows = (
        db.query(UserBadge)
        .filter(UserBadge.user_id == current_user.id)
        .order_by(UserBadge.awarded_at.desc())
        .all()
    )

    return LearningHistoryResponse(
        streak_summary=_to_streak_summary(profile),
        transactions=[
            ExpTransactionSummary(
                id=t.id,
                delta_exp=t.delta_exp,
                balance_after=t.balance_after,
                tx_type=t.tx_type,
                reference_id=t.reference_id,
                description=t.description,
                created_at=t.created_at,
            )
            for t in tx_rows
        ],
        daily_activity=[
            DailyActivitySummary(
                activity_local_date=a.activity_local_date,
                activity_type=a.activity_type,
                streak_cycle_id=a.streak_cycle_id,
                streak_day_number=a.streak_day_number,
                task_id=a.task_id,
                exp_delta=a.exp_delta,
            )
            for a in activity_rows
        ],
        badges=[_to_badge_summary(b) for b in badge_rows],
    )


@router.patch("/preferences", response_model=StreakSummary)
def update_learning_preferences(
    payload: LearningPreferencesUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update user_timezone or auto_streak_protection with strict timezone validation."""
    gamification = get_gamification_service(db)
    profile = gamification._get_or_create_profile_locked(current_user.id)

    if payload.user_timezone is not None:
        try:
            resolve_timezone(payload.user_timezone)
        except ValueError as err:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err))
        profile.user_timezone = payload.user_timezone.strip()

    if payload.auto_streak_protection is not None:
        profile.auto_streak_protection = payload.auto_streak_protection

    db.commit()
    db.refresh(profile)
    return _to_streak_summary(profile)


@router.post("/streak/refill", response_model=StreakRefillResponse)
def refill_broken_streak(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    now_utc: datetime = Depends(get_learning_now),
):
    """Spend EXP to refill a recently broken 1-day streak while keeping queued tasks."""
    gamification = get_gamification_service(db)
    try:
        res = gamification.refill_broken_streak(current_user.id, now_utc=now_utc)
        db.commit()
        db.refresh(res["profile"])
    except ValueError as err:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err))
    except Exception as exc:
        db.rollback()
        logger.error(f"Failed streak refill for user {current_user.id}: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail="Database error during streak refill")

    return StreakRefillResponse(
        streak_summary=_to_streak_summary(res["profile"]),
        exp_spent=res["exp_spent"],
        notice=res["notice"],
    )


@router.get("/peers", response_model=LearningPeersResponse)
def get_anonymized_peers(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return privacy-safe peer avatar pins and per-day score benchmarks for the Saga Map."""
    max_nodes = getattr(settings, "LEARNING_SAGA_MAP_MAX_NODES", 20)
    milestone_nodes = {5, 10, 15, 20}
    palette = ["#ec4899", "#8b5cf6", "#06b6d4", "#f59e0b", "#10b981"]

    user_completed = (
        db.query(DailyLearningTask)
        .filter(
            DailyLearningTask.user_id == current_user.id,
            DailyLearningTask.status == "COMPLETED",
        )
        .count()
    )
    current_user_day = max(1, min(max_nodes, user_completed + 1))

    peer_rows = (
        db.query(
            DailyLearningTask.user_id,
            func.count(DailyLearningTask.id).label("done_count"),
            func.max(DailyLearningTask.last_attempt_score).label("best_score"),
        )
        .filter(
            DailyLearningTask.status == "COMPLETED",
            DailyLearningTask.user_id != current_user.id,
        )
        .group_by(DailyLearningTask.user_id)
        .order_by(func.count(DailyLearningTask.id).desc())
        .limit(8)
        .all()
    )

    peers: List[PeerPinSummary] = []
    for idx, row in enumerate(peer_rows, start=1):
        node = max(1, min(max_nodes, int(row.done_count or 0) + 1))
        peers.append(
            PeerPinSummary(
                label=f"Learner {idx}",
                initials=f"L{idx}",
                color=palette[(idx - 1) % len(palette)],
                day_node=node,
                is_milestone_node=node in milestone_nodes,
                best_score=round(float(row.best_score or 75.0), 1),
            )
        )

    # Provide neutral cohort pace markers if DB has fewer than 3 other active learners
    if len(peers) < 3:
        pace_nodes = [
            min(max_nodes, max(1, current_user_day + 2)),
            min(max_nodes, 5),
            min(max_nodes, 10),
        ]
        pace_scores = [84.0, 78.0, 91.0]
        for slot_i in range(3 - len(peers)):
            p_num = len(peers) + 1
            node = pace_nodes[slot_i % len(pace_nodes)]
            peers.append(
                PeerPinSummary(
                    label=f"Cohort Pace {p_num}",
                    initials=f"C{p_num}",
                    color=palette[(p_num - 1) % len(palette)],
                    day_node=node,
                    is_milestone_node=node in milestone_nodes,
                    best_score=pace_scores[slot_i % len(pace_scores)],
                )
            )

    leaderboard_by_day: Dict[int, List[PeerPinSummary]] = {}
    for day in range(1, max_nodes + 1):
        day_entries = [p for p in peers if p.day_node >= day][:3]
        if not day_entries:
            day_entries = sorted(peers, key=lambda p: p.best_score, reverse=True)[:3]
        leaderboard_by_day[day] = day_entries

    return LearningPeersResponse(
        max_nodes=max_nodes,
        current_user_day=current_user_day,
        peers=peers,
        leaderboard_by_day=leaderboard_by_day,
    )


@router.get("/session-summary/{session_id}", response_model=SessionLearningSummaryResponse)
def get_session_learning_summary(
    session_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return weaknesses identified and improvement badges unlocked for a user's session."""
    session = (
        db.query(InterviewSession)
        .filter(
            InterviewSession.id == session_id,
            InterviewSession.user_id == current_user.id,
        )
        .first()
    )
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Interview session not found")

    weaknesses = (
        db.query(UserWeakness)
        .filter(
            UserWeakness.user_id == current_user.id,
            UserWeakness.last_source_session_id == session_id,
            UserWeakness.status.in_(["OPEN", "IN_PROGRESS"]),
        )
        .order_by(UserWeakness.priority_score.desc())
        .all()
    )
    names = _skill_name_map(db, [w.skill_id for w in weaknesses])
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

    all_badges = (
        db.query(UserBadge)
        .filter(UserBadge.user_id == current_user.id)
        .order_by(UserBadge.awarded_at.desc())
        .all()
    )
    session_badges = [
        _to_badge_summary(b)
        for b in all_badges
        if isinstance(b.metadata_json, dict) and b.metadata_json.get("session_id") == str(session_id)
    ]

    queue_total = (
        db.query(DailyLearningTask)
        .filter(
            DailyLearningTask.user_id == current_user.id,
            DailyLearningTask.status.in_(["ACTIVE", "PENDING"]),
        )
        .count()
    )

    return SessionLearningSummaryResponse(
        session_id=session_id,
        weaknesses_count=len(weakness_summaries),
        queue_total=queue_total,
        weaknesses=weakness_summaries,
        newly_unlocked_badges=session_badges,
    )
