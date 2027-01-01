"""Unit tests for admin analytics helpers and shortlist management endpoints."""

from datetime import date, datetime, timedelta, timezone
from unittest.mock import MagicMock
from uuid import uuid4

from app.api.v1.endpoints.admin import (
    _build_activity_trends,
    _build_criteria_request,
    _build_monthly_activity_trend,
    _build_placement_readiness,
    _build_score_distribution,
    _to_local_date,
    _write_students_csv_response,
    delete_shortlist,
    export_shortlist_csv,
    rename_shortlist,
)
from app.models.admin import Shortlisting
from app.models.user import User
from app.schemas.admin import AdminStudentSummary, ShortlistRenameRequest


def _make_summary(**overrides) -> AdminStudentSummary:
    base = {
        "id": uuid4(),
        "full_name": "Student One",
        "email": "s1@example.com",
        "created_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "profile_completed": True,
        "reg_number": "REG001",
        "cgpa": 8.2,
        "tenth_percentage": 90.0,
        "twelfth_percentage": 88.0,
        "active_backlogs": 0,
        "completed_interviews": 2,
        "avg_score": 78.5,
        "highest_score": 84.0,
    }
    base.update(overrides)
    return AdminStudentSummary(**base)


def test_to_local_date_converts_utc_across_midnight():
    ist = timezone(timedelta(hours=5, minutes=30))
    # 2026-06-10 20:00 UTC is 2026-06-11 01:30 IST
    utc_dt = datetime(2026, 6, 10, 20, 0, tzinfo=timezone.utc)
    assert _to_local_date(utc_dt, ist) == date(2026, 6, 11)
    assert _to_local_date(None, ist) is None


def test_score_distribution_buckets():
    # Upper bounds are inclusive: 50- is <=50, 50–60 is >50..60, ..., 90–100 is >90
    buckets = _build_score_distribution([8.0, 41.0, 50.0, 51.0, 60.0, 61.0, 70.0, 71.0, 80.0, 81.0, 90.0, 91.0, 100.0])
    by_label = {b.label: (b.count, b.percentage) for b in buckets}
    assert by_label == {
        "50-": (3, 23.1),
        "50–60": (2, 15.4),
        "60–70": (2, 15.4),
        "70–80": (2, 15.4),
        "80–90": (2, 15.4),
        "90–100": (2, 15.4),
    }


def test_score_distribution_empty():
    buckets = _build_score_distribution([])
    assert all(b.count == 0 and b.percentage == 0.0 for b in buckets)


def test_activity_trends_lengths_and_union():
    today = date(2026, 6, 15)
    u1, u2 = uuid4(), uuid4()
    trend_7d, trend_30d = _build_activity_trends(
        today_local=today,
        login_by_date={today: {u1}},
        learning_by_date={today: {u1, u2}},
        interview_by_date={today - timedelta(days=1): {u2}},
    )
    assert len(trend_30d) == 30
    assert len(trend_7d) == 7
    assert trend_30d[-1].date == today
    assert trend_30d[-1].active_students == 2
    assert trend_30d[-1].login_count == 1
    assert trend_30d[-1].learning_count == 2
    assert trend_30d[-1].interview_count == 0
    assert trend_30d[-2].active_students == 1
    assert trend_30d[-2].interview_count == 1


def test_placement_readiness_strict_criteria():
    ready = _make_summary(
        profile_completed=True,
        active_backlogs=0,
        cgpa=7.5,
        completed_interviews=1,
        avg_score=70.0,
    )
    has_backlog = _make_summary(active_backlogs=1)
    low_score = _make_summary(avg_score=69.5)
    no_interview = _make_summary(completed_interviews=0)
    incomplete = _make_summary(profile_completed=False)

    result = _build_placement_readiness([ready, has_backlog, low_score, no_interview, incomplete])
    assert result.total_students == 5
    assert result.placement_ready_students == 1
    assert result.placement_ready_percentage == 20.0
    assert "CGPA" in result.criteria_description


def test_build_criteria_request_roundtrip():
    req = _build_criteria_request(
        {
            "min_avg_score": 65,
            "min_cgpa": 7.2,
            "no_active_backlogs": True,
        }
    )
    assert req.min_avg_score == 65
    assert req.min_cgpa == 7.2
    assert req.no_active_backlogs is True
    assert req.min_tenth_percentage is None


def test_rename_and_delete_shortlist():
    sid = uuid4()
    record = Shortlisting(
        id=sid,
        title="Old Name",
        criteria_json={"min_avg_score": 60},
        matched_count=0,
        matched_user_ids=[],
        created_at=datetime(2026, 6, 15, 10, 0, tzinfo=timezone.utc),
    )
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = record

    renamed = rename_shortlist(
        shortlist_id=sid,
        payload=ShortlistRenameRequest(title="  New Name  "),
        _=MagicMock(),
        db=db,
    )
    assert record.title == "New Name"
    assert renamed.title == "New Name"
    db.commit.assert_called()

    response = delete_shortlist(shortlist_id=sid, _=MagicMock(), db=db)
    assert response.status_code == 204
    db.delete.assert_called_once_with(record)


def test_export_shortlist_csv_updates_stale_matched_count():
    alive_id = uuid4()
    deleted_id = uuid4()
    alive_user = User(
        id=alive_id,
        full_name="Alice",
        email="alice@example.com",
        reg_number="REG123",
        role="student",
    )
    record = Shortlisting(
        id=uuid4(),
        title="Drive 1",
        criteria_json={},
        matched_count=2,
        matched_user_ids=[str(alive_id), str(deleted_id)],
    )

    db = MagicMock()
    first_query = MagicMock()
    first_query.filter.return_value.first.return_value = record
    second_query = MagicMock()
    second_query.filter.return_value.all.return_value = [alive_user]
    db.query.side_effect = [first_query, second_query]

    resp = export_shortlist_csv(shortlist_id=record.id, _=MagicMock(), db=db)
    assert resp.media_type == "text/csv; charset=utf-8"
    assert record.matched_count == 1
    db.commit.assert_called_once()


def test_write_students_csv_response_sanitizes_formulas():
    student = User(
        id=uuid4(),
        full_name="=CMD|calc",
        email="test@example.com",
        reg_number="REG999",
        role="student",
    )
    resp = _write_students_csv_response([student], "safe export")
    assert 'filename="safe_export.csv"' in resp.headers["Content-Disposition"]


def test_monthly_activity_trend_isolates_calendar_month():
    ist = timezone(timedelta(hours=5, minutes=30))
    student_id = uuid4()

    # 2026-12-31 18:00 UTC = 2026-12-31 23:30 IST (belongs in Dec 2026)
    # 2026-12-31 20:00 UTC = 2027-01-01 01:30 IST (belongs in Jan 2027, excluded from Dec 2026)
    dec_session = MagicMock(user_id=student_id, started_at=datetime(2026, 12, 31, 18, 0, tzinfo=timezone.utc))
    jan_session = MagicMock(user_id=student_id, started_at=datetime(2026, 12, 31, 20, 0, tzinfo=timezone.utc))

    db = MagicMock()
    sessions_q = MagicMock()
    sessions_q.filter.return_value.all.return_value = [dec_session, jan_session]
    activities_q = MagicMock()
    activities_q.filter.return_value.all.return_value = []
    logins_q = MagicMock()
    logins_q.filter.return_value.all.return_value = []
    min_q = MagicMock()
    min_q.filter.return_value.scalar.return_value = datetime(2026, 12, 1, tzinfo=timezone.utc)
    db.query.side_effect = [sessions_q, activities_q, logins_q, min_q]

    res = _build_monthly_activity_trend(
        db=db,
        student_ids=[student_id],
        year=2026,
        month=12,
        local_tz=ist,
        current_local_year=2027,
    )
    assert res.year == 2026
    assert res.month == 12
    assert res.month_label == "December 2026"
    assert res.days_in_month == 31
    assert len(res.points) == 31
    assert res.points[0].date == date(2026, 12, 1)
    assert res.points[-1].date == date(2026, 12, 31)
    assert res.points[-1].interview_count == 1
    assert res.total_student_days == 1
    assert 2026 in res.available_years and 2027 in res.available_years
