"""Admin Analytics, Student Performance Profiles, and Shortlisting Endpoints."""

import csv
from datetime import datetime, timedelta, timezone
import io
from pathlib import Path
import re
from typing import Dict, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_admin
from app.models.admin import Shortlisting
from app.models.interview import InterviewSession
from app.models.learning import (
    DailyLearningTask,
    LearningDailyActivity,
    UserBadge,
    UserLearningProfile,
    UserWeakness,
)
from app.models.user import User
from app.schemas.admin import (
    AdminBadgeItem,
    AdminInterviewScoreItem,
    AdminLearningProgress,
    AdminOverviewResponse,
    AdminStudentDetailResponse,
    AdminStudentsListResponse,
    AdminStudentSummary,
    ShortlistFilterRequest,
    ShortlistHistoryResponse,
    ShortlistPreviewResponse,
    ShortlistSaveResponse,
    ShortlistSummary,
)

router = APIRouter()


def _badge_image_lookup() -> Dict[str, str]:
    """Map catalog badge codes to /rewards/badges/... URLs when PNG files exist."""
    configured = (getattr(settings, "REWARDS_DIR", "") or "").strip()
    rewards_dir = (
        Path(configured)
        if configured
        else Path(__file__).resolve().parents[5] / "rewards"
    )
    mapping: Dict[str, str] = {}
    for entry in getattr(settings, "REWARDS_CATALOG", []):
        if entry.get("type") != "badge":
            continue
        rel = entry.get("image_unlocked")
        if rel and (rewards_dir / rel).is_file():
            mapping[entry["code"]] = f"/rewards/{rel}"
    return mapping


def _build_student_summaries(
    db: Session,
    students: List[User],
) -> List[AdminStudentSummary]:
    if not students:
        return []

    student_ids = [s.id for s in students]

    # Batch interview stats for all students in one query
    session_rows = (
        db.query(
            InterviewSession.user_id,
            func.count(InterviewSession.id).label("completed_count"),
            func.avg(InterviewSession.overall_score).label("avg_score"),
            func.max(InterviewSession.overall_score).label("max_score"),
        )
        .filter(
            InterviewSession.user_id.in_(student_ids),
            InterviewSession.status.in_(["COMPLETED", "ENDED"]),
            InterviewSession.overall_score.isnot(None),
        )
        .group_by(InterviewSession.user_id)
        .all()
    )
    interview_map = {row.user_id: row for row in session_rows}

    # Batch learning profiles
    profiles = (
        db.query(UserLearningProfile)
        .filter(UserLearningProfile.user_id.in_(student_ids))
        .all()
    )
    profile_map = {p.user_id: p for p in profiles}

    # Batch badge counts
    badge_rows = (
        db.query(UserBadge.user_id, func.count(UserBadge.id).label("badge_count"))
        .filter(UserBadge.user_id.in_(student_ids))
        .group_by(UserBadge.user_id)
        .all()
    )
    badge_map = {row.user_id: int(row.badge_count or 0) for row in badge_rows}

    summaries: List[AdminStudentSummary] = []
    for s in students:
        iv = interview_map.get(s.id)
        prof = profile_map.get(s.id)
        avg_score = round(float(iv.avg_score), 1) if iv and iv.avg_score is not None else None
        max_score = round(float(iv.max_score), 1) if iv and iv.max_score is not None else None

        summaries.append(
            AdminStudentSummary(
                id=s.id,
                full_name=s.full_name,
                email=s.email,
                created_at=s.created_at,
                last_login_at=s.last_login_at,
                profile_completed=bool(s.profile_completed),
                reg_number=s.reg_number,
                cgpa=s.cgpa,
                tenth_percentage=s.tenth_percentage,
                twelfth_percentage=s.twelfth_percentage,
                active_backlogs=s.active_backlogs,
                completed_interviews=int(iv.completed_count or 0) if iv else 0,
                avg_score=avg_score,
                highest_score=max_score,
                current_streak=int(prof.current_streak or 0) if prof else 0,
                longest_streak=int(prof.longest_streak or 0) if prof else 0,
                exp_balance=int(prof.exp_balance or 0) if prof else 0,
                streak_points=int(prof.streak_points or 0) if prof else 0,
                badges_count=badge_map.get(s.id, 0),
            )
        )
    return summaries


def _apply_shortlist_filters(
    summaries: List[AdminStudentSummary],
    payload: ShortlistFilterRequest,
) -> List[AdminStudentSummary]:
    matched: List[AdminStudentSummary] = []
    for student in summaries:
        if payload.min_avg_score is not None:
            if student.avg_score is None or student.avg_score < payload.min_avg_score:
                continue
        if payload.min_cgpa is not None:
            if student.cgpa is None or student.cgpa < payload.min_cgpa:
                continue
        if payload.min_twelfth_percentage is not None:
            if student.twelfth_percentage is None or student.twelfth_percentage < payload.min_twelfth_percentage:
                continue
        if payload.min_tenth_percentage is not None:
            if student.tenth_percentage is None or student.tenth_percentage < payload.min_tenth_percentage:
                continue
        if payload.no_active_backlogs:
            if student.active_backlogs is None or student.active_backlogs > 0:
                continue
        matched.append(student)
    return matched


def _criteria_dict(payload: ShortlistFilterRequest) -> Dict[str, object]:
    criteria: Dict[str, object] = {}
    if payload.min_avg_score is not None:
        criteria["min_avg_score"] = payload.min_avg_score
    if payload.min_cgpa is not None:
        criteria["min_cgpa"] = payload.min_cgpa
    if payload.min_twelfth_percentage is not None:
        criteria["min_twelfth_percentage"] = payload.min_twelfth_percentage
    if payload.min_tenth_percentage is not None:
        criteria["min_tenth_percentage"] = payload.min_tenth_percentage
    if payload.no_active_backlogs:
        criteria["no_active_backlogs"] = True
    return criteria


def _to_shortlist_summary(row: Shortlisting) -> ShortlistSummary:
    return ShortlistSummary(
        id=row.id,
        title=row.title,
        criteria_json=dict(row.criteria_json or {}),
        matched_count=int(row.matched_count or 0),
        matched_user_ids=list(row.matched_user_ids or []),
        created_at=row.created_at,
    )


@router.get("/overview", response_model=AdminOverviewResponse)
def get_admin_overview(
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Return high-level platform analytics and the 4 most recent shortlistings."""
    now_utc = datetime.now(timezone.utc)
    today_start = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
    seven_days_ago = now_utc - timedelta(days=7)

    total_users = (
        db.query(func.count(User.id)).filter(User.role == "student").scalar() or 0
    )

    daily_login_ids = {
        row[0]
        for row in db.query(User.id)
        .filter(User.role == "student", User.last_login_at >= today_start)
        .all()
    }
    daily_activity_ids = {
        row[0]
        for row in db.query(LearningDailyActivity.user_id)
        .filter(LearningDailyActivity.activity_local_date == now_utc.date())
        .all()
    }
    daily_users = len(daily_login_ids | daily_activity_ids)

    active_login_ids = {
        row[0]
        for row in db.query(User.id)
        .filter(User.role == "student", User.last_login_at >= seven_days_ago)
        .all()
    }
    active_session_ids = {
        row[0]
        for row in db.query(InterviewSession.user_id)
        .filter(InterviewSession.started_at >= seven_days_ago, InterviewSession.user_id.isnot(None))
        .all()
    }
    active_users = len(active_login_ids | active_session_ids)

    avg_score_row = (
        db.query(
            func.avg(InterviewSession.overall_score).label("avg_score"),
            func.count(InterviewSession.id).label("total_completed"),
        )
        .filter(
            InterviewSession.status.in_(["COMPLETED", "ENDED"]),
            InterviewSession.overall_score.isnot(None),
        )
        .first()
    )
    avg_score = (
        round(float(avg_score_row.avg_score), 1)
        if avg_score_row and avg_score_row.avg_score is not None
        else None
    )
    total_completed = int(avg_score_row.total_completed or 0) if avg_score_row else 0

    recent_rows = (
        db.query(Shortlisting)
        .order_by(Shortlisting.created_at.desc())
        .limit(4)
        .all()
    )

    return AdminOverviewResponse(
        total_users=int(total_users),
        daily_users=daily_users,
        active_users=active_users,
        avg_score=avg_score,
        total_completed_interviews=total_completed,
        recent_shortlistings=[_to_shortlist_summary(r) for r in recent_rows],
    )


@router.get("/students", response_model=AdminStudentsListResponse)
def list_students_for_admin(
    search: Optional[str] = Query(default=None, max_length=120),
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Return leaderboards (top performer, streak, EXP) and searchable student list."""
    all_students = (
        db.query(User)
        .filter(User.role == "student")
        .order_by(User.full_name.asc())
        .all()
    )
    all_summaries = _build_student_summaries(db, all_students)

    scored = [s for s in all_summaries if s.avg_score is not None]
    top_performer = max(scored, key=lambda s: s.avg_score, default=None)
    top_streak = max(all_summaries, key=lambda s: s.current_streak, default=None)
    top_exp = max(all_summaries, key=lambda s: s.exp_balance, default=None)

    filtered = all_summaries
    if search and search.strip():
        needle = search.strip().lower()
        filtered = [
            s
            for s in all_summaries
            if needle in s.full_name.lower()
            or needle in s.email.lower()
            or needle in (s.reg_number or "").lower()
        ]

    return AdminStudentsListResponse(
        total_students=len(all_summaries),
        top_performer=top_performer,
        top_streak=top_streak,
        top_exp=top_exp,
        students=filtered,
    )


@router.get("/students/{student_id}", response_model=AdminStudentDetailResponse)
def get_student_detail_for_admin(
    student_id: UUID,
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Return the complete performance profile for one student."""
    student = (
        db.query(User)
        .filter(User.id == student_id, User.role == "student")
        .first()
    )
    if student is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student not found.",
        )

    summary = _build_student_summaries(db, [student])[0]

    interview_rows = (
        db.query(InterviewSession)
        .filter(InterviewSession.user_id == student.id)
        .order_by(InterviewSession.started_at.desc())
        .all()
    )
    interviews = [
        AdminInterviewScoreItem(
            session_id=row.id,
            overall_score=round(float(row.overall_score), 1) if row.overall_score is not None else None,
            status=row.status,
            completed_questions=int(row.completed_questions or 0),
            started_at=row.started_at,
            completed_at=row.completed_at,
        )
        for row in interview_rows
    ]

    badge_images = _badge_image_lookup()
    badge_rows = (
        db.query(UserBadge)
        .filter(UserBadge.user_id == student.id)
        .order_by(UserBadge.awarded_at.desc())
        .all()
    )
    badges = [
        AdminBadgeItem(
            badge_code=b.badge_code,
            badge_name=b.badge_name,
            category=b.category,
            awarded_at=b.awarded_at,
            image_url=badge_images.get(b.badge_code),
        )
        for b in badge_rows
    ]

    completed_tasks = (
        db.query(func.count(DailyLearningTask.id))
        .filter(
            DailyLearningTask.user_id == student.id,
            DailyLearningTask.status == "COMPLETED",
        )
        .scalar()
        or 0
    )
    pending_tasks = (
        db.query(func.count(DailyLearningTask.id))
        .filter(
            DailyLearningTask.user_id == student.id,
            DailyLearningTask.status.in_(["ACTIVE", "PENDING"]),
        )
        .scalar()
        or 0
    )
    open_weaknesses = (
        db.query(func.count(UserWeakness.id))
        .filter(
            UserWeakness.user_id == student.id,
            UserWeakness.status.in_(["OPEN", "IN_PROGRESS"]),
        )
        .scalar()
        or 0
    )
    thirty_days_ago = datetime.now(timezone.utc).date() - timedelta(days=30)
    active_days_recent = (
        db.query(func.count(LearningDailyActivity.id))
        .filter(
            LearningDailyActivity.user_id == student.id,
            LearningDailyActivity.activity_local_date >= thirty_days_ago,
        )
        .scalar()
        or 0
    )
    last_activity_date = (
        db.query(func.max(LearningDailyActivity.activity_local_date))
        .filter(LearningDailyActivity.user_id == student.id)
        .scalar()
    )

    return AdminStudentDetailResponse(
        student=summary,
        interviews=interviews,
        badges=badges,
        learning_progress=AdminLearningProgress(
            completed_tasks=int(completed_tasks),
            pending_tasks=int(pending_tasks),
            open_weaknesses=int(open_weaknesses),
            active_days_recent=int(active_days_recent),
            last_activity_date=last_activity_date,
        ),
    )


@router.post("/shortlist/preview", response_model=ShortlistPreviewResponse)
def preview_shortlist(
    payload: ShortlistFilterRequest,
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Filter students by the selected criteria without saving a shortlist run."""
    students = db.query(User).filter(User.role == "student").all()
    summaries = _build_student_summaries(db, students)
    matched = _apply_shortlist_filters(summaries, payload)
    matched.sort(key=lambda s: (s.avg_score or -1, s.cgpa or -1), reverse=True)

    return ShortlistPreviewResponse(
        matched_count=len(matched),
        criteria_json=_criteria_dict(payload),
        students=matched,
    )


@router.post("/shortlist", response_model=ShortlistSaveResponse, status_code=status.HTTP_201_CREATED)
def save_shortlist(
    payload: ShortlistFilterRequest,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Run shortlisting filters and save the result to shortlisting history."""
    students = db.query(User).filter(User.role == "student").all()
    summaries = _build_student_summaries(db, students)
    matched = _apply_shortlist_filters(summaries, payload)
    matched.sort(key=lambda s: (s.avg_score or -1, s.cgpa or -1), reverse=True)

    title = (payload.title or "").strip()
    if not title:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Shortlist Title is required.",
        )

    record = Shortlisting(
        title=title,
        created_by_id=current_admin.id,
        criteria_json=_criteria_dict(payload),
        matched_count=len(matched),
        matched_user_ids=[str(s.id) for s in matched],
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    return ShortlistSaveResponse(
        shortlisting=_to_shortlist_summary(record),
        students=matched,
    )


@router.get("/shortlists", response_model=ShortlistHistoryResponse)
def list_shortlist_history(
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Return full shortlisting history ordered newest first."""
    rows = db.query(Shortlisting).order_by(Shortlisting.created_at.desc()).all()
    return ShortlistHistoryResponse(
        shortlistings=[_to_shortlist_summary(r) for r in rows]
    )


def _safe_csv_cell(value: str) -> str:
    """Prevent spreadsheet formula injection when opening exported CSVs in Excel."""
    if value and value[0] in ("=", "+", "-", "@"):
        return f"'{value}"
    return value


@router.get("/shortlists/{shortlist_id}/export")
def export_shortlist_csv(
    shortlist_id: UUID,
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Export strictly S.NO, Name, Email, and Reg Number for a saved shortlist as CSV."""
    record = db.query(Shortlisting).filter(Shortlisting.id == shortlist_id).first()
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Shortlisting record not found.",
        )

    raw_ids = list(record.matched_user_ids or [])
    parsed_ids: List[UUID] = []
    for raw_id in raw_ids:
        try:
            parsed_ids.append(UUID(str(raw_id)))
        except (ValueError, TypeError):
            continue

    users_by_id: Dict[UUID, User] = {}
    if parsed_ids:
        matched_users = db.query(User).filter(User.id.in_(parsed_ids)).all()
        users_by_id = {u.id: u for u in matched_users}

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["S.NO", "Name", "Email", "Reg Number"])

    serial = 1
    for uid in parsed_ids:
        student = users_by_id.get(uid)
        if student is None:
            continue
        writer.writerow([
            serial,
            _safe_csv_cell(student.full_name or ""),
            _safe_csv_cell(student.email or ""),
            _safe_csv_cell(student.reg_number or ""),
        ])
        serial += 1

    safe_title = re.sub(r"[^A-Za-z0-9_-]+", "_", record.title).strip("_") or "shortlist"
    filename = f"{safe_title}.csv"
    buffer.seek(0)
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
