"""Admin Analytics, Student Performance Profiles, and Shortlisting Endpoints."""

import calendar
import csv
from datetime import date, datetime, timedelta, timezone, tzinfo
import io
from pathlib import Path
import re
from typing import Dict, List, Optional, Set, Tuple
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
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
from app.models.skill import Skill
from app.models.user import User
from app.schemas.admin import (
    ActivityTrendPoint,
    AdminBadgeItem,
    AdminInterviewScoreItem,
    AdminLearningProgress,
    AdminOverviewResponse,
    AdminStudentDetailResponse,
    AdminStudentsListResponse,
    AdminStudentSummary,
    IncompleteStudentsResponse,
    KnowledgeGapItem,
    MonthlyActivityTrendResponse,
    PlacementReadinessSummary,
    ProfileCompletionSummary,
    ScoreDistributionBucket,
    ShortlistDetailResponse,
    ShortlistFilterRequest,
    ShortlistHistoryResponse,
    ShortlistPreviewResponse,
    ShortlistRenameRequest,
    ShortlistSaveResponse,
    ShortlistSummary,
)

router = APIRouter()

PLACEMENT_READY_CRITERIA_TEXT = (
    "Completed profile, 0 active backlogs, CGPA ≥ 7.0, ≥ 1 completed interview, and Avg Score ≥ 70."
)
PLATFORM_TIMEZONE_NAME = "Asia/Kolkata"


def _get_platform_tz() -> tzinfo:
    """Use the same default timezone as UserLearningProfile so dates align."""
    try:
        return ZoneInfo(PLATFORM_TIMEZONE_NAME)
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=5, minutes=30))


def _to_local_date(dt: Optional[datetime], local_tz: tzinfo) -> Optional[date]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(local_tz).date()


def _parse_uuid_list(raw_ids: List[object]) -> List[UUID]:
    parsed: List[UUID] = []
    for raw_id in raw_ids:
        try:
            parsed.append(UUID(str(raw_id)))
        except (ValueError, TypeError):
            continue
    return parsed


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


def _build_criteria_request(criteria: Dict[str, object]) -> ShortlistFilterRequest:
    return ShortlistFilterRequest(
        min_avg_score=criteria.get("min_avg_score"),
        min_cgpa=criteria.get("min_cgpa"),
        min_twelfth_percentage=criteria.get("min_twelfth_percentage"),
        min_tenth_percentage=criteria.get("min_tenth_percentage"),
        no_active_backlogs=bool(criteria.get("no_active_backlogs", False)),
    )


def _build_score_distribution(student_avg_scores: List[float]) -> List[ScoreDistributionBucket]:
    """Group students by their individual average interview score."""
    buckets = [
        ("50-", 0.0, 50.0),
        ("50–60", 50.0, 60.0),
        ("60–70", 60.0, 70.0),
        ("70–80", 70.0, 80.0),
        ("80–90", 80.0, 90.0),
        ("90–100", 90.0, 100.0),
    ]
    counts = [0, 0, 0, 0, 0, 0]
    for score in student_avg_scores:
        if score <= 50.0:
            counts[0] += 1
        elif score <= 60.0:
            counts[1] += 1
        elif score <= 70.0:
            counts[2] += 1
        elif score <= 80.0:
            counts[3] += 1
        elif score <= 90.0:
            counts[4] += 1
        else:
            counts[5] += 1

    total = len(student_avg_scores)
    result: List[ScoreDistributionBucket] = []
    for (label, min_s, max_s), count in zip(buckets, counts):
        pct = round((count / total) * 100.0, 1) if total > 0 else 0.0
        result.append(
            ScoreDistributionBucket(
                label=label,
                min_score=min_s,
                max_score=max_s,
                count=count,
                percentage=pct,
            )
        )
    return result


def _build_activity_trends(
    today_local: date,
    login_by_date: Dict[date, Set[UUID]],
    learning_by_date: Dict[date, Set[UUID]],
    interview_by_date: Dict[date, Set[UUID]],
) -> Tuple[List[ActivityTrendPoint], List[ActivityTrendPoint]]:
    trend_30d: List[ActivityTrendPoint] = []
    start_date = today_local - timedelta(days=29)
    for offset in range(30):
        day = start_date + timedelta(days=offset)
        logins = login_by_date.get(day, set())
        learning = learning_by_date.get(day, set())
        interviews = interview_by_date.get(day, set())
        active = logins | learning | interviews
        trend_30d.append(
            ActivityTrendPoint(
                date=day,
                active_students=len(active),
                login_count=len(logins),
                learning_count=len(learning),
                interview_count=len(interviews),
            )
        )
    trend_7d = trend_30d[-7:]
    return trend_7d, trend_30d


def _build_common_knowledge_gaps(
    db: Session,
    student_ids: List[UUID],
    total_students: int,
) -> List[KnowledgeGapItem]:
    if not student_ids or total_students == 0:
        return []

    rows = (
        db.query(
            UserWeakness.user_id,
            UserWeakness.subtopic_key,
            UserWeakness.subtopic_display,
            Skill.display_name,
            Skill.canonical_name,
        )
        .join(Skill, Skill.id == UserWeakness.skill_id)
        .filter(
            UserWeakness.user_id.in_(student_ids),
            UserWeakness.status.in_(["OPEN", "IN_PROGRESS"]),
        )
        .all()
    )

    grouped: Dict[Tuple[str, str, str], Set[UUID]] = {}
    for row in rows:
        skill_name = row.display_name or row.canonical_name or ""
        key = (row.subtopic_key, row.subtopic_display, skill_name)
        grouped.setdefault(key, set()).add(row.user_id)

    items: List[KnowledgeGapItem] = []
    for (subtopic_key, subtopic_display, skill_name), user_set in grouped.items():
        count = len(user_set)
        pct = round((count / total_students) * 100.0, 1)
        items.append(
            KnowledgeGapItem(
                subtopic_key=subtopic_key,
                subtopic_display=subtopic_display,
                skill_name=skill_name or None,
                student_count=count,
                percentage=pct,
            )
        )

    items.sort(key=lambda item: (-item.student_count, item.subtopic_display.lower()))
    return items[:10]


def _build_placement_readiness(summaries: List[AdminStudentSummary]) -> PlacementReadinessSummary:
    total_students = len(summaries)
    ready_count = 0
    for s in summaries:
        if not s.profile_completed:
            continue
        if s.active_backlogs is None or s.active_backlogs > 0:
            continue
        if s.cgpa is None or s.cgpa < 7.0:
            continue
        if s.completed_interviews < 1:
            continue
        if s.avg_score is None or s.avg_score < 70.0:
            continue
        ready_count += 1

    pct = round((ready_count / total_students) * 100.0, 1) if total_students > 0 else 0.0
    return PlacementReadinessSummary(
        total_students=total_students,
        placement_ready_students=ready_count,
        placement_ready_percentage=pct,
        criteria_description=PLACEMENT_READY_CRITERIA_TEXT,
    )


def _live_matched_counts(db: Session, rows: List[Shortlisting]) -> Dict[UUID, int]:
    """Count existing student accounts referenced by each shortlist (excludes deleted users)."""
    all_parsed_by_row: Dict[UUID, List[UUID]] = {}
    all_candidate_ids: Set[UUID] = set()
    for row in rows:
        parsed = _parse_uuid_list(list(row.matched_user_ids or []))
        all_parsed_by_row[row.id] = parsed
        all_candidate_ids.update(parsed)

    existing_student_ids: Set[UUID] = set()
    if all_candidate_ids:
        existing_student_ids = {
            r[0]
            for r in db.query(User.id)
            .filter(User.id.in_(list(all_candidate_ids)), User.role == "student")
            .all()
        }

    counts: Dict[UUID, int] = {}
    for row in rows:
        unique_ids = set(all_parsed_by_row.get(row.id, []))
        counts[row.id] = len(unique_ids & existing_student_ids)
    return counts


def _to_shortlist_summary(
    row: Shortlisting,
    live_matched_count: Optional[int] = None,
) -> ShortlistSummary:
    matched_count = (
        live_matched_count
        if live_matched_count is not None
        else int(row.matched_count or 0)
    )
    return ShortlistSummary(
        id=row.id,
        title=row.title,
        criteria_json=dict(row.criteria_json or {}),
        matched_count=matched_count,
        matched_user_ids=list(row.matched_user_ids or []),
        created_at=row.created_at,
    )


def _write_students_csv_response(students: List[User], title: str) -> StreamingResponse:
    """Build a downloadable CSV with strictly S.NO, Name, Email, and Reg Number."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["S.NO", "Name", "Email", "Reg Number"])

    for serial, student in enumerate(students, start=1):
        writer.writerow([
            serial,
            _safe_csv_cell(student.full_name or ""),
            _safe_csv_cell(student.email or ""),
            _safe_csv_cell(student.reg_number or ""),
        ])

    safe_title = re.sub(r"[^A-Za-z0-9_-]+", "_", title).strip("_") or "students"
    filename = f"{safe_title}.csv"
    buffer.seek(0)
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _build_monthly_activity_trend(
    db: Session,
    student_ids: List[UUID],
    year: int,
    month: int,
    local_tz: tzinfo,
    current_local_year: int,
) -> MonthlyActivityTrendResponse:
    """Build daily student session-start counts strictly within one calendar month."""
    days_in_month = calendar.monthrange(year, month)[1]
    month_start = date(year, month, 1)
    month_end = date(year, month, days_in_month)
    month_label = f"{calendar.month_name[month]} {year}"

    # Pad UTC query boundaries by 1 day so local-date edges are never dropped
    utc_start = datetime.combine(
        month_start - timedelta(days=1),
        datetime.min.time(),
        tzinfo=timezone.utc,
    )
    utc_end = datetime.combine(
        month_end + timedelta(days=2),
        datetime.min.time(),
        tzinfo=timezone.utc,
    )

    interview_by_date: Dict[date, Set[UUID]] = {}
    learning_by_date: Dict[date, Set[UUID]] = {}
    login_by_date: Dict[date, Set[UUID]] = {}
    earliest_year = current_local_year

    if student_ids:
        session_rows = (
            db.query(InterviewSession.user_id, InterviewSession.started_at)
            .filter(
                InterviewSession.user_id.in_(student_ids),
                InterviewSession.started_at >= utc_start,
                InterviewSession.started_at < utc_end,
            )
            .all()
        )
        for row in session_rows:
            local_day = _to_local_date(row.started_at, local_tz)
            if local_day is not None and month_start <= local_day <= month_end:
                interview_by_date.setdefault(local_day, set()).add(row.user_id)

        activity_rows = (
            db.query(
                LearningDailyActivity.user_id,
                LearningDailyActivity.activity_local_date,
            )
            .filter(
                LearningDailyActivity.user_id.in_(student_ids),
                LearningDailyActivity.activity_local_date >= month_start,
                LearningDailyActivity.activity_local_date <= month_end,
            )
            .all()
        )
        for row in activity_rows:
            learning_by_date.setdefault(row.activity_local_date, set()).add(row.user_id)

        login_rows = (
            db.query(User.id, User.last_login_at)
            .filter(
                User.id.in_(student_ids),
                User.last_login_at.isnot(None),
                User.last_login_at >= utc_start,
                User.last_login_at < utc_end,
            )
            .all()
        )
        for row in login_rows:
            local_login = _to_local_date(row.last_login_at, local_tz)
            if local_login is not None and month_start <= local_login <= month_end:
                login_by_date.setdefault(local_login, set()).add(row.id)

        earliest_started = (
            db.query(func.min(InterviewSession.started_at))
            .filter(InterviewSession.user_id.in_(student_ids))
            .scalar()
        )
        earliest_local = _to_local_date(earliest_started, local_tz)
        if earliest_local is not None:
            earliest_year = min(earliest_year, earliest_local.year)

    min_year = min(earliest_year, year, current_local_year - 1)
    max_year = max(current_local_year, year)
    available_years = list(range(min_year, max_year + 1))

    points: List[ActivityTrendPoint] = []
    total_student_days = 0
    for day_num in range(1, days_in_month + 1):
        current_day = date(year, month, day_num)
        logins = login_by_date.get(current_day, set())
        learning = learning_by_date.get(current_day, set())
        interviews = interview_by_date.get(current_day, set())
        active = logins | learning | interviews
        total_student_days += len(interviews)
        points.append(
            ActivityTrendPoint(
                date=current_day,
                active_students=len(active),
                login_count=len(logins),
                learning_count=len(learning),
                interview_count=len(interviews),
            )
        )

    return MonthlyActivityTrendResponse(
        year=year,
        month=month,
        month_label=month_label,
        days_in_month=days_in_month,
        total_student_days=total_student_days,
        available_years=available_years,
        points=points,
    )


@router.get("/activity-trend", response_model=MonthlyActivityTrendResponse)
def get_monthly_activity_trend(
    year: Optional[int] = Query(default=None, ge=2000, le=2100),
    month: Optional[int] = Query(default=None, ge=1, le=12),
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Return daily student session-start counts strictly for the requested calendar month."""
    local_tz = _get_platform_tz()
    today_local = datetime.now(local_tz).date()
    target_year = year if year is not None else today_local.year
    target_month = month if month is not None else today_local.month

    student_ids = [
        row[0] for row in db.query(User.id).filter(User.role == "student").all()
    ]
    return _build_monthly_activity_trend(
        db=db,
        student_ids=student_ids,
        year=target_year,
        month=target_month,
        local_tz=local_tz,
        current_local_year=today_local.year,
    )


@router.get("/overview", response_model=AdminOverviewResponse)
def get_admin_overview(
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Return student-only platform analytics and the 4 most recent shortlistings."""
    local_tz = _get_platform_tz()
    today_local = datetime.now(local_tz).date()
    trend_start_local = today_local - timedelta(days=29)
    seven_days_ago_local = today_local - timedelta(days=6)
    # Pad UTC boundary by 1 day on each side so no local-date rows are missed
    utc_query_start = datetime.combine(
        trend_start_local - timedelta(days=1),
        datetime.min.time(),
        tzinfo=timezone.utc,
    )

    students = db.query(User).filter(User.role == "student").all()
    student_ids = [s.id for s in students]
    total_users = len(students)

    summaries = _build_student_summaries(db, students)

    completed_profile_count = sum(1 for s in students if s.profile_completed)
    incomplete_profile_count = total_users - completed_profile_count
    completion_pct = (
        round((completed_profile_count / total_users) * 100.0, 1)
        if total_users > 0
        else 0.0
    )
    profile_completion = ProfileCompletionSummary(
        completed_students=completed_profile_count,
        incomplete_students=incomplete_profile_count,
        completion_percentage=completion_pct,
    )

    login_by_date: Dict[date, Set[UUID]] = {}
    for s in students:
        local_login_date = _to_local_date(s.last_login_at, local_tz)
        if local_login_date is not None and trend_start_local <= local_login_date <= today_local:
            login_by_date.setdefault(local_login_date, set()).add(s.id)

    learning_by_date: Dict[date, Set[UUID]] = {}
    interview_by_date: Dict[date, Set[UUID]] = {}
    scored_values: List[float] = []

    if student_ids:
        activity_rows = (
            db.query(
                LearningDailyActivity.user_id,
                LearningDailyActivity.activity_local_date,
            )
            .filter(
                LearningDailyActivity.user_id.in_(student_ids),
                LearningDailyActivity.activity_local_date >= trend_start_local,
                LearningDailyActivity.activity_local_date <= today_local,
            )
            .all()
        )
        for row in activity_rows:
            learning_by_date.setdefault(row.activity_local_date, set()).add(row.user_id)

        recent_session_rows = (
            db.query(InterviewSession.user_id, InterviewSession.started_at)
            .filter(
                InterviewSession.user_id.in_(student_ids),
                InterviewSession.started_at >= utc_query_start,
            )
            .all()
        )
        for row in recent_session_rows:
            local_start = _to_local_date(row.started_at, local_tz)
            if local_start is not None and trend_start_local <= local_start <= today_local:
                interview_by_date.setdefault(local_start, set()).add(row.user_id)

        score_rows = (
            db.query(InterviewSession.overall_score)
            .filter(
                InterviewSession.user_id.in_(student_ids),
                InterviewSession.status.in_(["COMPLETED", "ENDED"]),
                InterviewSession.overall_score.isnot(None),
            )
            .all()
        )
        scored_values = [float(r[0]) for r in score_rows if r[0] is not None]

    daily_users = len(
        login_by_date.get(today_local, set())
        | learning_by_date.get(today_local, set())
        | interview_by_date.get(today_local, set())
    )

    active_7d_ids: Set[UUID] = set()
    for offset in range(7):
        day = seven_days_ago_local + timedelta(days=offset)
        active_7d_ids.update(login_by_date.get(day, set()))
        active_7d_ids.update(learning_by_date.get(day, set()))
        active_7d_ids.update(interview_by_date.get(day, set()))
    active_users = len(active_7d_ids)

    avg_score = (
        round(sum(scored_values) / len(scored_values), 1)
        if scored_values
        else None
    )
    total_completed = len(scored_values)
    student_avg_scores = [s.avg_score for s in summaries if s.avg_score is not None]
    score_distribution = _build_score_distribution(student_avg_scores)
    trend_7d, trend_30d = _build_activity_trends(
        today_local,
        login_by_date,
        learning_by_date,
        interview_by_date,
    )
    common_gaps = _build_common_knowledge_gaps(db, student_ids, total_users)
    placement_readiness = _build_placement_readiness(summaries)

    recent_rows = (
        db.query(Shortlisting)
        .order_by(Shortlisting.created_at.desc())
        .limit(4)
        .all()
    )
    live_counts = _live_matched_counts(db, recent_rows)

    return AdminOverviewResponse(
        total_users=total_users,
        daily_users=daily_users,
        active_users=active_users,
        avg_score=avg_score,
        total_completed_interviews=total_completed,
        recent_shortlistings=[
            _to_shortlist_summary(r, live_matched_count=live_counts.get(r.id))
            for r in recent_rows
        ],
        score_distribution=score_distribution,
        activity_trend_7d=trend_7d,
        activity_trend_30d=trend_30d,
        profile_completion=profile_completion,
        common_knowledge_gaps=common_gaps,
        placement_readiness=placement_readiness,
    )


@router.get("/students/incomplete", response_model=IncompleteStudentsResponse)
def list_incomplete_students_for_admin(
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Return all student accounts whose academic profile is incomplete."""
    incomplete_students = (
        db.query(User)
        .filter(User.role == "student", User.profile_completed.is_(False))
        .order_by(User.full_name.asc())
        .all()
    )
    summaries = _build_student_summaries(db, incomplete_students)
    return IncompleteStudentsResponse(
        total_incomplete=len(summaries),
        students=summaries,
    )


@router.get("/students/incomplete/export")
def export_incomplete_students_csv(
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Export incomplete-profile student accounts as CSV."""
    incomplete_students = (
        db.query(User)
        .filter(User.role == "student", User.profile_completed.is_(False))
        .order_by(User.full_name.asc())
        .all()
    )
    return _write_students_csv_response(incomplete_students, "incomplete_profiles")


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


@router.post("/shortlist/export")
def export_shortlist_preview_csv(
    payload: ShortlistFilterRequest,
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Export matching students directly from filter criteria without saving a shortlist."""
    students = db.query(User).filter(User.role == "student").all()
    summaries = _build_student_summaries(db, students)
    matched = _apply_shortlist_filters(summaries, payload)
    matched.sort(key=lambda s: (s.avg_score or -1, s.cgpa or -1), reverse=True)

    users_by_id = {u.id: u for u in students}
    ordered_users = [users_by_id[s.id] for s in matched if s.id in users_by_id]
    title = (payload.title or "").strip() or "shortlist_preview"
    return _write_students_csv_response(ordered_users, title)


@router.get("/shortlists", response_model=ShortlistHistoryResponse)
def list_shortlist_history(
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Return full shortlisting history ordered newest first with live student counts."""
    rows = db.query(Shortlisting).order_by(Shortlisting.created_at.desc()).all()
    live_counts = _live_matched_counts(db, rows)
    return ShortlistHistoryResponse(
        shortlistings=[
            _to_shortlist_summary(r, live_matched_count=live_counts.get(r.id))
            for r in rows
        ]
    )


@router.get("/shortlists/{shortlist_id}", response_model=ShortlistDetailResponse)
def get_shortlist_detail(
    shortlist_id: UUID,
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """View a saved shortlist and recheck eligibility against current student data."""
    record = db.query(Shortlisting).filter(Shortlisting.id == shortlist_id).first()
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Shortlisting record not found.",
        )

    parsed_ids = list(dict.fromkeys(_parse_uuid_list(list(record.matched_user_ids or []))))
    existing_students: List[User] = []
    if parsed_ids:
        matched_rows = (
            db.query(User)
            .filter(User.id.in_(parsed_ids), User.role == "student")
            .all()
        )
        users_by_id = {u.id: u for u in matched_rows}
        existing_students = [users_by_id[uid] for uid in parsed_ids if uid in users_by_id]

    deleted_count = len(parsed_ids) - len(existing_students)
    summaries = _build_student_summaries(db, existing_students)
    criteria_req = _build_criteria_request(dict(record.criteria_json or {}))
    eligible = _apply_shortlist_filters(summaries, criteria_req)
    eligible.sort(key=lambda s: (s.avg_score or -1, s.cgpa or -1), reverse=True)
    ineligible_count = len(existing_students) - len(eligible)

    return ShortlistDetailResponse(
        shortlisting=_to_shortlist_summary(record, live_matched_count=len(existing_students)),
        eligible_students=eligible,
        ineligible_count=ineligible_count,
        deleted_count=deleted_count,
    )


@router.patch("/shortlists/{shortlist_id}", response_model=ShortlistSummary)
def rename_shortlist(
    shortlist_id: UUID,
    payload: ShortlistRenameRequest,
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Rename a saved shortlist."""
    record = db.query(Shortlisting).filter(Shortlisting.id == shortlist_id).first()
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Shortlisting record not found.",
        )

    new_title = payload.title.strip()
    if not new_title:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Shortlist Title cannot be empty.",
        )

    record.title = new_title
    db.commit()
    db.refresh(record)
    live_counts = _live_matched_counts(db, [record])
    return _to_shortlist_summary(record, live_matched_count=live_counts.get(record.id))


@router.delete("/shortlists/{shortlist_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_shortlist(
    shortlist_id: UUID,
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Delete a saved shortlist record."""
    record = db.query(Shortlisting).filter(Shortlisting.id == shortlist_id).first()
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Shortlisting record not found.",
        )

    db.delete(record)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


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

    parsed_ids = list(dict.fromkeys(_parse_uuid_list(list(record.matched_user_ids or []))))
    users_by_id: Dict[UUID, User] = {}
    if parsed_ids:
        matched_users = (
            db.query(User)
            .filter(User.id.in_(parsed_ids), User.role == "student")
            .all()
        )
        users_by_id = {u.id: u for u in matched_users}

    ordered_students = [users_by_id[uid] for uid in parsed_ids if uid in users_by_id]

    # Keep stored matched_count accurate when student accounts were deleted
    actual_count = len(ordered_students)
    if int(record.matched_count or 0) != actual_count:
        record.matched_count = actual_count
        db.commit()

    return _write_students_csv_response(ordered_students, record.title)
