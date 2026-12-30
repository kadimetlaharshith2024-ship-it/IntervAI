"""Learning Plan, Daily Micro-Task & Gamification Endpoints (Modules L3 & L4)."""

from contextlib import contextmanager
from datetime import date, datetime, timezone
import hashlib
import logging
from pathlib import Path
import threading
from typing import Any, Dict, Iterator, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, text
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.interview import InterviewSession
from app.models.learning import (
    DailyLearningTask,
    ExpTransaction,
    LearningDailyActivity,
    LearningTaskAttempt,
    RewardRedemption,
    StreakPointTransaction,
    UserBadge,
    UserLearningProfile,
    UserWeakness,
)
from app.models.skill import Skill
from app.models.user import User
from app.schemas.learning import (
    ConvertExpRequest,
    ConvertExpResponse,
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
    MCQQuestion,
    MCQResult,
    PeerPinSummary,
    RedeemRewardRequest,
    RedeemRewardResponse,
    RetryTaskResponse,
    RewardCatalogItem,
    RewardsCatalogResponse,
    SessionLearningSummaryResponse,
    StreakPointTransactionSummary,
    StreakRefillResponse,
    StreakSummary,
    TodayLearningTaskResponse,
    UserBadgeSummary,
)
from app.services.learning.gamification_service import get_gamification_service, resolve_timezone
from app.services.learning.task_evaluator import task_evaluator
from app.services.learning.task_generator import (
    generate_lesson_paragraphs_with_gemini,
    generate_mcqs_with_gemini,
    schedule_task_content_generation,
)
from app.services.learning.weakness_service import (
    _select_latest_evaluated_answers,
    get_weakness_service,
)
from app.services.learning.plan_service import get_plan_service

logger = logging.getLogger(__name__)

router = APIRouter()

_pipeline_locks_guard = threading.Lock()
_pipeline_locks: Dict[str, threading.Lock] = {}


def _user_advisory_lock_key(user_id: UUID) -> int:
    """Derive a stable signed 64-bit integer key for PostgreSQL advisory locks."""
    digest = hashlib.sha256(f"learning_pipeline:{user_id}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=True)


def _get_in_process_user_lock(user_id: UUID) -> threading.Lock:
    key = str(user_id)
    with _pipeline_locks_guard:
        lock = _pipeline_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _pipeline_locks[key] = lock
        return lock


@contextmanager
def _try_user_pipeline_lock(db: Session, user_id: UUID) -> Iterator[bool]:
    """Acquire non-blocking in-process + PostgreSQL session advisory lock for a user.

    Session-scoped advisory locks remain held across inner commits so the entire
    check -> extract -> plan-build sequence is serialized across workers.
    """
    local_lock = _get_in_process_user_lock(user_id)
    if not local_lock.acquire(blocking=False):
        yield False
        return

    pg_lock_key: Optional[int] = None
    pg_acquired = False
    try:
        bind = db.get_bind()
        is_postgres = bind is not None and bind.dialect.name == "postgresql"
        if is_postgres:
            pg_lock_key = _user_advisory_lock_key(user_id)
            row = db.execute(
                text("SELECT pg_try_advisory_lock(:key)"),
                {"key": pg_lock_key},
            ).scalar()
            pg_acquired = bool(row)
            if not pg_acquired:
                yield False
                return
        yield True
    finally:
        if pg_acquired and pg_lock_key is not None:
            try:
                db.execute(
                    text("SELECT pg_advisory_unlock(:key)"),
                    {"key": pg_lock_key},
                )
            except Exception as exc:
                logger.warning(f"Failed to release advisory lock for user {user_id}: {exc}")
        local_lock.release()


def _has_evaluating_session(db: Session, user_id: UUID) -> bool:
    """Return True if the user has an interview currently being evaluated."""
    found = (
        db.query(InterviewSession.id)
        .filter(
            InterviewSession.user_id == user_id,
            InterviewSession.status == "EVALUATING",
        )
        .first()
    )
    return found is not None


def _compute_genuine_pipeline_flags(db: Session, user_id: UUID) -> Dict[str, Any]:
    """Compute real outstanding work flags without treating lock contention as pending."""
    evaluating = _has_evaluating_session(db, user_id)

    content_generating = (
        db.query(DailyLearningTask.id)
        .filter(
            DailyLearningTask.user_id == user_id,
            DailyLearningTask.status.in_(["ACTIVE", "PENDING"]),
            DailyLearningTask.content_status.in_(["PARAGRAPHS_GENERATING", "QUESTIONS_GENERATING"]),
        )
        .first()
        is not None
    )

    completed_count = int(
        db.query(func.count(DailyLearningTask.id))
        .filter(
            DailyLearningTask.user_id == user_id,
            DailyLearningTask.status == "COMPLETED",
        )
        .scalar()
        or 0
    )
    current_day = max(1, completed_count + 1)

    profile = (
        db.query(UserLearningProfile)
        .filter(UserLearningProfile.user_id == user_id)
        .first()
    )
    displayed_days = max(100, int(profile.roadmap_displayed_days or 100)) if profile else 100

    # Check whether any backlog task exists while initial Days 1-3 or next Day (current_day+1) is missing
    has_backlog = (
        db.query(DailyLearningTask.id)
        .filter(
            DailyLearningTask.user_id == user_id,
            DailyLearningTask.assigned_day.is_(None),
            DailyLearningTask.status.in_(["ACTIVE", "PENDING"]),
        )
        .first()
        is not None
    )
    allocation_pending = False
    if has_backlog:
        assigned_days = {
            row[0]
            for row in db.query(DailyLearningTask.assigned_day)
            .filter(
                DailyLearningTask.user_id == user_id,
                DailyLearningTask.assigned_day.isnot(None),
                DailyLearningTask.status != "CANCELLED",
            )
            .all()
        }
        needed_days = set(range(1, 4)) | {current_day, current_day + 1}
        allocation_pending = any(d not in assigned_days for d in needed_days)

    return {
        "evaluation_in_progress": evaluating,
        "content_generating": content_generating,
        "allocation_pending": allocation_pending,
        "pipeline_pending": bool(evaluating or content_generating or allocation_pending),
        "displayed_days": displayed_days,
        "current_day": current_day,
    }


def ensure_learning_pipeline_for_user(db: Session, user_id: UUID) -> Dict[str, Any]:
    """Ensure weaknesses are extracted and backlog tasks exist for recent COMPLETED sessions.

    Called ONLY by GET /learning/plan (never /learning/today).
    Never processes incomplete/EVALUATING sessions and never triggers infinite self-healing
    on weaknesses whose tasks are already COMPLETED or previously FAILED generation.
    A harmless lock collision is NOT reported as pipeline_pending.
    """
    results: Dict[str, Any] = {
        "sessions_processed": 0,
        "weaknesses_extracted": 0,
        "plan_refreshed": False,
    }

    with _try_user_pipeline_lock(db, user_id) as acquired:
        if not acquired:
            return {**results, **_compute_genuine_pipeline_flags(db, user_id)}

        recent_sessions = (
            db.query(InterviewSession)
            .filter(
                InterviewSession.user_id == user_id,
                InterviewSession.status == "COMPLETED",
            )
            .order_by(InterviewSession.completed_at.desc().nullslast())
            .limit(5)
            .all()
        )

        min_required = getattr(settings, "MIN_EVALUATED_ANSWERS_FOR_LEVEL_UPDATE", 4)
        for session in recent_sessions:
            state = dict(session.session_state or {})
            if state.get("weaknesses_extracted"):
                continue

            answers = _select_latest_evaluated_answers(db, session.id)
            if len(answers) < min_required:
                continue

            weakness_result = get_weakness_service(db).extract_and_upsert_from_session(session.id)
            logger.info(f"Weakness extraction for session {session.id}: {weakness_result}")
            results["sessions_processed"] += 1
            if weakness_result.get("success") and weakness_result.get("created", 0) > 0:
                results["weaknesses_extracted"] += weakness_result.get("created", 0)

            should_refresh = (
                weakness_result.get("created", 0) > 0
                or weakness_result.get("updated", 0) > 0
                or weakness_result.get("improved", 0) > 0
                or db.query(UserWeakness.id)
                .filter(
                    UserWeakness.user_id == user_id,
                    (
                        (UserWeakness.source_session_id == session.id)
                        | (UserWeakness.last_source_session_id == session.id)
                    ),
                )
                .first()
                is not None
            )
            if should_refresh:
                plan_result = get_plan_service(db).build_or_refresh_plan(user_id)
                logger.info(f"Learning plan refresh for user {user_id}: {plan_result}")
                results["plan_refreshed"] = True

            # Refresh state from DB after inner commits, then track JSON mutation explicitly
            db.refresh(session)
            updated_state = dict(session.session_state or {})
            if not updated_state.get("weaknesses_extracted"):
                updated_state["weaknesses_extracted"] = True
                updated_state["weaknesses_extracted_at"] = datetime.now(timezone.utc).isoformat()
                session.session_state = updated_state
                flag_modified(session, "session_state")
                db.commit()

        # Safe self-heal: ONLY check PENDING weaknesses that have zero tasks of ANY status
        # (ACTIVE, PENDING, OR COMPLETED). Never retry GENERATED or FAILED weaknesses.
        if not results["plan_refreshed"]:
            pending_ids = [
                row[0]
                for row in db.query(UserWeakness.id)
                .filter(
                    UserWeakness.user_id == user_id,
                    UserWeakness.status.in_(["OPEN", "IN_PROGRESS"]),
                    UserWeakness.generation_status == "PENDING",
                )
                .all()
            ]
            if pending_ids:
                any_task_weakness_ids = {
                    row[0]
                    for row in db.query(DailyLearningTask.weakness_id)
                    .filter(
                        DailyLearningTask.user_id == user_id,
                        DailyLearningTask.weakness_id.isnot(None),
                    )
                    .distinct()
                    .all()
                }
                if any(wid not in any_task_weakness_ids for wid in pending_ids):
                    plan_result = get_plan_service(db).build_or_refresh_plan(user_id)
                    logger.info(f"Self-healed pending weaknesses for user {user_id}: {plan_result}")
                    results["plan_refreshed"] = True

        # Ensure initial Days 1-3 and current expansion window are consistent (idempotent, no rebuild)
        plan_svc = get_plan_service(db)
        flags = _compute_genuine_pipeline_flags(db, user_id)
        if flags["allocation_pending"]:
            plan_svc.allocate_initial_days(user_id, count=3)
            plan_svc.allocate_day(user_id, flags["current_day"])
            plan_svc.allocate_day(user_id, flags["current_day"] + 1)
        plan_svc.ensure_roadmap_expansion(user_id, flags["current_day"])

    return {**results, **_compute_genuine_pipeline_flags(db, user_id)}


def _completed_exp_map(db: Session, tasks: List[DailyLearningTask]) -> Dict[UUID, int]:
    """Batch-fetch exp_delta for completed tasks in one query (no query if empty)."""
    completed_ids = [t.id for t in tasks if t.status == "COMPLETED" and t.completed_local_date]
    if not completed_ids:
        return {}

    rows = (
        db.query(LearningDailyActivity.task_id, LearningDailyActivity.exp_delta)
        .filter(
            LearningDailyActivity.task_id.in_(completed_ids),
            LearningDailyActivity.activity_type == "COMPLETED",
        )
        .all()
    )
    exp_by_task: Dict[UUID, int] = {}
    for task_id, exp_delta in rows:
        if task_id not in exp_by_task:
            exp_by_task[task_id] = exp_delta or 0
    return exp_by_task


def get_learning_now() -> datetime:
    """Dependency returning current UTC time (overridable in clock-frozen tests)."""
    return datetime.now(timezone.utc)


def _to_task_summary(
    task: DailyLearningTask,
    skill_name: str,
    exp_awarded: int = 0,
) -> LearningTaskSummary:
    return LearningTaskSummary(
        id=task.id,
        weakness_id=task.weakness_id,
        skill_id=task.skill_id,
        skill_name=skill_name,
        queue_position=task.queue_position,
        assigned_day=task.assigned_day,
        step_index=task.step_index,
        task_family=task.task_family,
        subtopic_key=task.subtopic_key,
        difficulty=task.difficulty,
        source=task.source,
        title=task.title,
        teaching_paragraph_1=task.teaching_paragraph_1 or "",
        teaching_paragraph_2=task.teaching_paragraph_2 or "",
        mcq_questions=[
            MCQQuestion(
                question=q.get("question", ""),
                options=q.get("options", []),
                correct_index=q.get("correct_index", 0),
                explanation=q.get("explanation", ""),
                difficulty_tier=q.get("difficulty_tier"),
            )
            for q in (task.mcq_questions or [])
        ],
        expected_key_points=list(task.expected_key_points or []),
        status=task.status,
        content_status=task.content_status or "PENDING",
        attempts_count=task.attempts_count or 0,
        last_attempt_score=task.last_attempt_score,
        completed_at=task.completed_at,
        exp_awarded=exp_awarded,
        reading_timer_seconds=getattr(settings, "LEARNING_READING_TIMER_SECONDS", 90),
        retry_cost_exp=getattr(settings, "LEARNING_TASK_RETRY_COST_EXP", 40),
    )


def _to_streak_summary(profile) -> StreakSummary:
    return StreakSummary(
        exp_balance=profile.exp_balance,
        streak_points=getattr(profile, "streak_points", 0) or 0,
        current_streak=profile.current_streak,
        longest_streak=profile.longest_streak,
        streak_cycle_id=profile.streak_cycle_id,
        recoverable_streak=getattr(profile, "recoverable_streak", 0) or 0,
        recoverable_missed_date=getattr(profile, "recoverable_missed_date", None),
        last_activity_local_date=profile.last_activity_local_date,
        user_timezone=profile.user_timezone,
        auto_streak_protection=profile.auto_streak_protection,
    )


def _resolve_rewards_dir() -> Path:
    configured = (getattr(settings, "REWARDS_DIR", "") or "").strip()
    if configured:
        return Path(configured)
    # backend/app/api/v1/endpoints/learning.py -> repo root is 5 parents up
    return Path(__file__).resolve().parents[5] / "rewards"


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
    """Read-only for queue (0 LLM calls): return today's task plus idempotent streak rollover state."""
    gamification = get_gamification_service(db)
    sync_info = gamification.sync_streak_state(current_user.id, now_utc=now_utc, commit=True)
    profile = sync_info["profile"]
    pipeline_state = _compute_genuine_pipeline_flags(db, current_user.id)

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
        exp_map = _completed_exp_map(db, [head])
        task_summary = _to_task_summary(head, names.get(head.skill_id, "Skill"), exp_map.get(head.id, 0))

    return TodayLearningTaskResponse(
        has_task=task_summary is not None,
        task=task_summary,
        completed_today=sync_info["completed_today"],
        queue_remaining=pending_count,
        open_weaknesses_count=open_weaknesses,
        displayed_days=pipeline_state["displayed_days"],
        current_day=pipeline_state["current_day"],
        evaluation_in_progress=pipeline_state["evaluation_in_progress"],
        content_generating=pipeline_state["content_generating"],
        allocation_pending=pipeline_state["allocation_pending"],
        pipeline_pending=pipeline_state["pipeline_pending"],
        protection_notice=sync_info["protection_notice"],
        streak_summary=_to_streak_summary(profile),
    )


@router.get("/plan", response_model=LearningPlanResponse)
def get_learning_plan(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return permanently assigned roadmap days, completed history, weaknesses, and expansion state."""
    pipeline_state = ensure_learning_pipeline_for_user(db, current_user.id)

    visible_queued = (
        db.query(DailyLearningTask)
        .filter(
            DailyLearningTask.user_id == current_user.id,
            DailyLearningTask.status.in_(["ACTIVE", "PENDING"]),
            DailyLearningTask.assigned_day.isnot(None),
        )
        .order_by(DailyLearningTask.assigned_day.asc())
        .all()
    )
    if not visible_queued:
        # Legacy fallback only if user has zero assigned rows of any status
        has_any_assigned = (
            db.query(DailyLearningTask.id)
            .filter(
                DailyLearningTask.user_id == current_user.id,
                DailyLearningTask.assigned_day.isnot(None),
                DailyLearningTask.status != "CANCELLED",
            )
            .first()
            is not None
        )
        if not has_any_assigned:
            visible_queued = (
                db.query(DailyLearningTask)
                .filter(
                    DailyLearningTask.user_id == current_user.id,
                    DailyLearningTask.status.in_(["ACTIVE", "PENDING"]),
                )
                .order_by(DailyLearningTask.queue_position.asc())
                .limit(20)
                .all()
            )

    completed = (
        db.query(DailyLearningTask)
        .filter(
            DailyLearningTask.user_id == current_user.id,
            DailyLearningTask.status == "COMPLETED",
        )
        .order_by(DailyLearningTask.assigned_day.asc().nullslast(), DailyLearningTask.completed_at.asc().nullslast())
        .all()
    )
    weaknesses = (
        db.query(UserWeakness)
        .filter(UserWeakness.user_id == current_user.id)
        .order_by(UserWeakness.priority_score.desc(), UserWeakness.updated_at.desc())
        .all()
    )

    all_skill_ids = (
        [t.skill_id for t in visible_queued]
        + [t.skill_id for t in completed]
        + [w.skill_id for w in weaknesses]
    )
    names = _skill_name_map(db, all_skill_ids)
    exp_map = _completed_exp_map(db, completed)

    queued_summaries = [_to_task_summary(t, names.get(t.skill_id, "Skill"), 0) for t in visible_queued]
    completed_summaries = [
        _to_task_summary(t, names.get(t.skill_id, "Skill"), exp_map.get(t.id, 0))
        for t in completed
    ]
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
            generation_status=w.generation_status or "PENDING",
            identified_gaps=list(w.identified_gaps or []),
        )
        for w in weaknesses
    ]

    return LearningPlanResponse(
        active_or_next=queued_summaries[0] if queued_summaries else None,
        pending_tasks=queued_summaries,
        completed_recent=completed_summaries,
        weaknesses=weakness_summaries,
        displayed_days=pipeline_state["displayed_days"],
        current_day=pipeline_state["current_day"],
        evaluation_in_progress=pipeline_state["evaluation_in_progress"],
        content_generating=pipeline_state["content_generating"],
        allocation_pending=pipeline_state["allocation_pending"],
        pipeline_pending=pipeline_state["pipeline_pending"],
    )


@router.post("/tasks/{task_id}/start-lesson", response_model=LearningTaskSummary)
def start_learning_task_lesson(
    task_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Prepare Day N's 2-paragraph explanation and trigger Day N+1 allocation + prefetch in background."""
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
    if task.status in ("CANCELLED",):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot start lesson for task in status '{task.status}'",
        )

    # Lookahead: while the user starts Day N's reading timer, allocate Day N+1 and prepare its content
    current_day_num = task.assigned_day or task.queue_position or 1
    plan_svc = get_plan_service(db)
    next_task = plan_svc.allocate_day(current_user.id, current_day_num + 1)
    plan_svc.ensure_roadmap_expansion(current_user.id, current_day_num)
    if next_task is not None and next_task.status != "COMPLETED" and next_task.content_status != "READY":
        try:
            schedule_task_content_generation(next_task.id)
        except Exception as exc:
            logger.warning(f"Failed to schedule lookahead content for Day {current_day_num + 1}: {exc}")

    updated = generate_lesson_paragraphs_with_gemini(db, task)
    names = _skill_name_map(db, [updated.skill_id])
    exp_map = _completed_exp_map(db, [updated])
    return _to_task_summary(updated, names.get(updated.skill_id, "Skill"), exp_map.get(updated.id, 0))


@router.post("/tasks/{task_id}/generate-questions", response_model=LearningTaskSummary)
def generate_learning_task_questions(
    task_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Generate 3 progressive MCQs (Easy, Medium, Hard) via Gemini while user is in the 90s session."""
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
    if task.status in ("CANCELLED",):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot generate questions for task in status '{task.status}'",
        )

    updated = generate_mcqs_with_gemini(db, task)
    names = _skill_name_map(db, [updated.skill_id])
    exp_map = _completed_exp_map(db, [updated])
    return _to_task_summary(updated, names.get(updated.skill_id, "Skill"), exp_map.get(updated.id, 0))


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
        retry_cost = getattr(settings, "LEARNING_TASK_RETRY_COST_EXP", 40)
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
            streak_points_awarded=0,
            streak_points=getattr(profile, "streak_points", 0) or 0,
            current_streak=profile.current_streak,
            longest_streak=profile.longest_streak,
            exp_balance=profile.exp_balance,
            protection_notice=sync_info["protection_notice"],
            unlocked_badges=[],
            retry_cost_exp=retry_cost,
            can_retry=(existing_attempt.score < 100.0 and profile.exp_balance >= retry_cost),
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

    # Evaluate MCQ answers if provided, otherwise fall back to text evaluation
    mcq_answers = getattr(payload, "mcq_answers", None) or []
    user_text = (payload.user_response or "").strip()
    if mcq_answers:
        eval_result = task_evaluator.evaluate_mcq_response(task, mcq_answers)
    elif user_text:
        eval_result = task_evaluator.evaluate_response(task, user_text)
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide mcq_answers or a non-empty user_response.",
        )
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
            user_response=user_text if not mcq_answers else "",
            mcq_answers=mcq_answers if mcq_answers else None,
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

        # Mark COMPLETED for MCQ submissions or passing text submissions; keep ACTIVE on failed text-only attempt
        if mcq_answers or eval_result["passed"]:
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
                current_user.id,
                task,
                now_utc=now_utc,
                mcq_results=eval_result.get("mcq_results", []),
                score=eval_result["score"],
            )
        else:
            if task.status == "PENDING":
                task.status = "ACTIVE"
            sync_info = gamification.sync_streak_state(current_user.id, now_utc=now_utc, commit=False)
            profile = sync_info["profile"]
            gamification_outcome = {
                "exp_awarded": 0,
                "exp_balance": profile.exp_balance,
                "streak_points_awarded": 0,
                "streak_points": getattr(profile, "streak_points", 0) or 0,
                "current_streak": profile.current_streak,
                "longest_streak": profile.longest_streak,
                "protection_notice": sync_info["protection_notice"],
                "unlocked_badges": [],
                "stars_earned": 0,
                "correct_count": 0,
            }

        db.commit()
        db.refresh(attempt)
        db.refresh(task)
    except Exception as exc:
        db.rollback()
        logger.error(f"Database persistence failed while submitting learning task {task_id}: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail="Database persistence failure while saving task attempt")

    # Progressive allocation & expansion: completing Day N unlocks Day N+1, so ensure Day N+2 is ready
    if task.status == "COMPLETED":
        try:
            unlocked_day = (task.assigned_day or task.queue_position or 1) + 1
            plan_svc = get_plan_service(db)
            plan_svc.ensure_roadmap_expansion(current_user.id, unlocked_day)
            next_allocated = plan_svc.allocate_day(current_user.id, unlocked_day + 1)
            if (
                next_allocated is not None
                and next_allocated.status != "COMPLETED"
                and next_allocated.content_status != "READY"
            ):
                schedule_task_content_generation(next_allocated.id)
        except Exception as alloc_exc:
            logger.warning(f"Post-completion lookahead allocation failed for user {current_user.id}: {alloc_exc}")

    retry_cost = getattr(settings, "LEARNING_TASK_RETRY_COST_EXP", 40)
    can_retry = bool(mcq_answers) and attempt.score < 100.0 and gamification_outcome["exp_balance"] >= retry_cost

    return LearningTaskSubmitResponse(
        task_id=task.id,
        attempt_id=attempt.id,
        score=attempt.score,
        passed=attempt.passed,
        task_status=task.status,
        feedback=attempt.feedback,
        missing_points=list(attempt.missing_points or []),
        mcq_results=[
            MCQResult(
                question_index=r["question_index"],
                question=r["question"],
                user_answer=r["user_answer"],
                correct_answer=r["correct_answer"],
                is_correct=r["is_correct"],
                explanation=r["explanation"],
                difficulty_tier=r.get("difficulty_tier"),
            )
            for r in eval_result.get("mcq_results", [])
        ],
        idempotent_replay=False,
        exp_awarded=gamification_outcome["exp_awarded"],
        streak_points_awarded=gamification_outcome.get("streak_points_awarded", 0),
        streak_points=gamification_outcome.get("streak_points", 0),
        current_streak=gamification_outcome["current_streak"],
        longest_streak=gamification_outcome["longest_streak"],
        exp_balance=gamification_outcome["exp_balance"],
        protection_notice=gamification_outcome["protection_notice"],
        unlocked_badges=[_to_badge_summary(b) for b in gamification_outcome["unlocked_badges"]],
        stars_earned=gamification_outcome.get("stars_earned", 0),
        correct_count=gamification_outcome.get("correct_count", 0),
        retry_cost_exp=retry_cost,
        can_retry=can_retry,
    )


@router.post("/tasks/{task_id}/retry", response_model=RetryTaskResponse)
def retry_learning_task(
    task_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Deduct heavy EXP penalty and reopen the task with the exact same 3 MCQs."""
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

    gamification = get_gamification_service(db)
    try:
        outcome = gamification.deduct_retry_exp_and_reopen_task(current_user.id, task)
        db.commit()
        db.refresh(task)
    except ValueError as err:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err))
    except Exception as exc:
        db.rollback()
        logger.error(f"Retry failed for learning task {task_id}: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail="Database persistence failure while retrying task")

    names = _skill_name_map(db, [task.skill_id])
    exp_map = _completed_exp_map(db, [task])
    return RetryTaskResponse(
        task=_to_task_summary(task, names.get(task.skill_id, "Skill"), exp_map.get(task.id, 0)),
        exp_spent=outcome["exp_spent"],
        exp_balance=outcome["exp_balance"],
        notice=outcome["notice"],
    )


@router.get("/history", response_model=LearningHistoryResponse)
def get_learning_history(
    year: Optional[int] = None,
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
    activity_query = db.query(LearningDailyActivity).filter(
        LearningDailyActivity.user_id == current_user.id
    )
    if year is not None:
        if year < 2000 or year > 2100:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Year must be between 2000 and 2100.",
            )
        activity_query = activity_query.filter(
            LearningDailyActivity.activity_local_date >= date(year, 1, 1),
            LearningDailyActivity.activity_local_date <= date(year, 12, 31),
        )
        activity_rows = activity_query.order_by(
            LearningDailyActivity.activity_local_date.desc()
        ).all()
    else:
        activity_rows = (
            activity_query.order_by(LearningDailyActivity.activity_local_date.desc())
            .limit(400)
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
    palette = ["#ec4899", "#8b5cf6", "#06b6d4", "#f59e0b", "#10b981"]

    user_completed = (
        db.query(func.count(DailyLearningTask.id))
        .filter(
            DailyLearningTask.user_id == current_user.id,
            DailyLearningTask.status == "COMPLETED",
        )
        .scalar()
        or 0
    )
    user_active_or_pending = (
        db.query(func.count(DailyLearningTask.id))
        .filter(
            DailyLearningTask.user_id == current_user.id,
            DailyLearningTask.status.in_(["ACTIVE", "PENDING"]),
        )
        .scalar()
        or 0
    )
    user_total_tasks = int(user_completed) + int(user_active_or_pending)
    current_user_day = max(1, int(user_completed) + 1)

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

    max_peer_day = max((int(row.done_count or 0) + 1 for row in peer_rows), default=1)
    max_nodes = max(1, user_total_tasks, current_user_day, max_peer_day)

    peers: List[PeerPinSummary] = []
    for idx, row in enumerate(peer_rows, start=1):
        node = max(1, int(row.done_count or 0) + 1)
        peers.append(
            PeerPinSummary(
                label=f"Learner {idx}",
                initials=f"L{idx}",
                color=palette[(idx - 1) % len(palette)],
                day_node=node,
                is_milestone_node=(node % 5 == 0),
                best_score=round(float(row.best_score or 75.0), 1),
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


@router.get("/rewards", response_model=RewardsCatalogResponse)
def get_rewards_catalog(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    now_utc: datetime = Depends(get_learning_now),
):
    """Return the rewards pipeline catalog, user Streak Points balance, and auto-detected merch media."""
    sync_info = get_gamification_service(db).sync_streak_state(
        current_user.id, now_utc=now_utc, commit=True
    )
    profile = sync_info["profile"]
    balance_sp = getattr(profile, "streak_points", 0) or 0

    redemptions = (
        db.query(RewardRedemption)
        .filter(RewardRedemption.user_id == current_user.id)
        .all()
    )
    redeemed_map = {r.reward_code: r for r in redemptions}

    sp_tx_rows = (
        db.query(StreakPointTransaction)
        .filter(StreakPointTransaction.user_id == current_user.id)
        .order_by(StreakPointTransaction.created_at.desc())
        .limit(30)
        .all()
    )

    rewards_dir = _resolve_rewards_dir()
    items: List[RewardCatalogItem] = []
    for entry in getattr(settings, "REWARDS_CATALOG", []):
        code = entry["code"]
        redemption = redeemed_map.get(code)
        image_front = entry.get("image_front")
        image_back = entry.get("image_back")
        badge_unlocked = entry.get("image_unlocked")
        badge_locked = entry.get("image_locked")
        video_file = entry.get("video_360")

        image_front_url = f"/rewards/{image_front}" if image_front and (rewards_dir / image_front).is_file() else None
        image_back_url = f"/rewards/{image_back}" if image_back and (rewards_dir / image_back).is_file() else None
        badge_image_url = f"/rewards/{badge_unlocked}" if badge_unlocked and (rewards_dir / badge_unlocked).is_file() else None
        badge_locked_image_url = f"/rewards/{badge_locked}" if badge_locked and (rewards_dir / badge_locked).is_file() else None
        has_video = bool(video_file and (rewards_dir / video_file).is_file())
        video_360_url = f"/rewards/{video_file}" if has_video else None

        items.append(
            RewardCatalogItem(
                code=code,
                name=entry["name"],
                type=entry["type"],
                cost_sp=int(entry["cost_sp"]),
                min_days_hint=int(entry["min_days_hint"]),
                description=entry["description"],
                accent=entry.get("accent", "amber"),
                redeemed=redemption is not None,
                redeemed_at=redemption.redeemed_at if redemption else None,
                can_afford=(redemption is None and balance_sp >= int(entry["cost_sp"])),
                image_front_url=image_front_url,
                image_back_url=image_back_url,
                badge_image_url=badge_image_url,
                badge_locked_image_url=badge_locked_image_url,
                video_360_url=video_360_url,
                has_video=has_video,
            )
        )

    return RewardsCatalogResponse(
        streak_summary=_to_streak_summary(profile),
        exp_to_sp_rate=getattr(settings, "EXP_TO_STREAK_POINTS_RATE", 10),
        streak_points_per_day=getattr(settings, "STREAK_POINTS_PER_DAY", 50),
        academic_year_note=getattr(
            settings,
            "REWARDS_ACADEMIC_YEAR_NOTE",
            "Every Academic year the Rewards changes so WORK HARD TO CLAIM THEM",
        ),
        rewards=items,
        recent_transactions=[
            StreakPointTransactionSummary(
                id=tx.id,
                delta_sp=tx.delta_sp,
                balance_after=tx.balance_after,
                tx_type=tx.tx_type,
                reference_id=tx.reference_id,
                description=tx.description,
                created_at=tx.created_at,
            )
            for tx in sp_tx_rows
        ],
    )


@router.post("/streak-points/convert", response_model=ConvertExpResponse)
def convert_exp_to_streak_points(
    payload: ConvertExpRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Convert EXP balance into Streak Points at the configured fixed rate."""
    gamification = get_gamification_service(db)
    try:
        res = gamification.convert_exp_to_streak_points(
            user_id=current_user.id,
            exp_amount=payload.exp_amount,
            idempotency_key=payload.idempotency_key,
        )
        db.commit()
        db.refresh(res["profile"])
    except ValueError as err:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err))
    except Exception as exc:
        db.rollback()
        logger.error(f"EXP->SP conversion failed for user {current_user.id}: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail="Database error during EXP conversion")

    return ConvertExpResponse(
        streak_summary=_to_streak_summary(res["profile"]),
        exp_spent=res["exp_spent"],
        streak_points_gained=res["streak_points_gained"],
        notice=res["notice"],
    )


@router.post("/rewards/redeem", response_model=RedeemRewardResponse)
def redeem_reward(
    payload: RedeemRewardRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Redeem a badge or merch reward using Streak Points."""
    gamification = get_gamification_service(db)
    try:
        res = gamification.redeem_reward(
            user_id=current_user.id,
            reward_code=payload.reward_code,
        )
        db.commit()
        db.refresh(res["profile"])
    except ValueError as err:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err))
    except Exception as exc:
        db.rollback()
        logger.error(f"Reward redemption failed for user {current_user.id}: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail="Database error during reward redemption")

    reward = res["reward"]
    return RedeemRewardResponse(
        streak_summary=_to_streak_summary(res["profile"]),
        reward_code=reward["code"],
        reward_name=reward["name"],
        cost_sp=int(reward["cost_sp"]),
        notice=res["notice"],
    )
