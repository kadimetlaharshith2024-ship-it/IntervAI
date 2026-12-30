from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.v1.endpoints.learning import get_learning_now
from app.core.database import get_db
from app.core.security import create_access_token
from app.main import app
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
from app.services.learning.gamification_service import GamificationService, compute_study_local_date
from app.services.learning.plan_service import PlanService


def _seed_user_and_many_tasks(db: Session, count: int = 12):
    tag = uuid4().hex[:8]
    user = User(
        id=uuid4(),
        email=f"l4_{tag}@example.com",
        password_hash="hashed",
        full_name=f"L4 User {tag}",
    )
    skill = Skill(
        canonical_name=f"l4_skill_{tag}",
        display_name=f"SynthEngine_{tag}",
        category="Backend",
        tier=1,
    )
    db.add_all([user, skill])
    db.flush()

    weakness = UserWeakness(
        user_id=user.id,
        skill_id=skill.id,
        subtopic_key="concurrency",
        subtopic_display="Concurrency",
        baseline_difficulty=2,
        baseline_score=40.0,
        latest_score=40.0,
        severity_score=60.0,
        priority_score=80.0,
        identified_gaps=["Thread safety, locks, and retries"],
        status="OPEN",
    )
    db.add(weakness)
    db.commit()

    PlanService(db).build_or_refresh_plan(user.id, steps_per_weakness=count, max_queue_size=count)
    tasks = (
        db.query(DailyLearningTask)
        .filter_by(user_id=user.id)
        .order_by(DailyLearningTask.queue_position.asc())
        .all()
    )
    return user, skill, weakness, tasks


def _cleanup_l4(db: Session, user_id, skill_id: int):
    u = db.query(User).filter(User.id == user_id).first()
    if u is not None:
        db.delete(u)
        db.flush()
    db.query(Skill).filter(Skill.id == skill_id).delete(synchronize_session=False)
    db.commit()


def test_study_local_date_timezone_and_grace_cutoff():
    # 2026-12-22 17:00 UTC == 22:30 IST -> 2026-12-22
    assert compute_study_local_date(datetime(2026, 12, 22, 17, 0, tzinfo=timezone.utc), "Asia/Kolkata", 3) == date(2026, 12, 22)
    # 2026-12-22 19:30 UTC == 2026-12-23 01:00 IST (< 03:00 cutoff -> still Dec 22 study day)
    assert compute_study_local_date(datetime(2026, 12, 22, 19, 30, tzinfo=timezone.utc), "Asia/Kolkata", 3) == date(2026, 12, 22)
    # 2026-12-22 21:35 UTC == 2026-12-23 03:05 IST (>= 03:00 cutoff -> Dec 23 study day)
    assert compute_study_local_date(datetime(2026, 12, 22, 21, 35, tzinfo=timezone.utc), "Asia/Kolkata", 3) == date(2026, 12, 23)


def test_consecutive_streak_same_day_double_credit_prevention_and_day10_milestone(db_session: Session):
    user, skill, _, tasks = _seed_user_and_many_tasks(db_session, count=12)
    token = create_access_token({"sub": str(user.id), "email": user.email})
    headers = {"Authorization": f"Bearer {token}"}
    good_answer = (
        f"In {skill.display_name}, thread safety uses proper locks and retry guards around shared concurrency state."
    )
    day1_utc = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    clock = {"now": day1_utc}

    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_learning_now] = lambda: clock["now"]
    try:
        with TestClient(app) as client:
            # Complete 2 tasks on Day 1: streak becomes 1 once, both award +25 EXP
            r1 = client.post(
                f"/api/v1/learning/tasks/{tasks[0].id}/submit",
                headers=headers,
                json={"user_response": good_answer, "idempotency_key": f"d1_a_{uuid4().hex[:6]}"},
            )
            assert r1.status_code == 200
            assert r1.json()["current_streak"] == 1
            assert r1.json()["exp_awarded"] == 25

            r1b = client.post(
                f"/api/v1/learning/tasks/{tasks[1].id}/submit",
                headers=headers,
                json={"user_response": good_answer, "idempotency_key": f"d1_b_{uuid4().hex[:6]}"},
            )
            assert r1b.status_code == 200
            assert r1b.json()["current_streak"] == 1
            assert r1b.json()["exp_balance"] == 50

            # Complete Days 2..10 cleanly
            for day_offset in range(1, 10):
                clock["now"] = day1_utc + timedelta(days=day_offset)
                task = tasks[1 + day_offset]
                resp = client.post(
                    f"/api/v1/learning/tasks/{task.id}/submit",
                    headers=headers,
                    json={"user_response": good_answer, "idempotency_key": f"d_{day_offset}_{uuid4().hex[:6]}"},
                )
                assert resp.status_code == 200
                body = resp.json()
                if day_offset == 9:
                    assert body["current_streak"] == 10
                    assert body["exp_awarded"] == 125  # 25 base + 100 milestone
                    assert any(b["badge_code"] == "STREAK_10" for b in body["unlocked_badges"])

            assert db_session.query(UserBadge).filter_by(user_id=user.id, badge_code="STREAK_10").count() == 1
    finally:
        app.dependency_overrides.clear()
        _cleanup_l4(db_session, user.id, skill.id)


def test_streak_protection_cases_150_30_0_exp_and_no_task_skip(db_session: Session):
    user, skill, _, tasks = _seed_user_and_many_tasks(db_session, count=4)
    gamification = GamificationService(db_session)
    token = create_access_token({"sub": str(user.id), "email": user.email})
    headers = {"Authorization": f"Bearer {token}"}

    # Scenario 1: 150 EXP, missed 1 day -> deducts 50 EXP, leaves 100, keeps head task queued
    profile = gamification._get_or_create_profile_locked(user.id)
    gamification._append_exp_transaction(
        profile, 150, "TASK_COMPLETION", None, f"seed_{uuid4().hex[:6]}", "Seed 150"
    )
    profile.current_streak = 4
    profile.longest_streak = 4
    profile.last_activity_local_date = date(2026, 12, 10)
    db_session.commit()

    clock = {"now": datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)}
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_learning_now] = lambda: clock["now"]
    try:
        with TestClient(app) as client:
            today_resp = client.get("/api/v1/learning/today", headers=headers)
            assert today_resp.status_code == 200
            td = today_resp.json()
            assert td["streak_summary"]["exp_balance"] == 100
            assert td["streak_summary"]["current_streak"] == 4
            assert "50 EXP used to protect" in td["protection_notice"]
            # Missed task MUST stay at queue head (protection never skips topics)
            assert td["task"]["id"] == str(tasks[0].id)

            # Missing a 2nd consecutive day exceeds consecutive protection limit -> resets streak
            clock["now"] = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
            today_resp2 = client.get("/api/v1/learning/today", headers=headers)
            assert today_resp2.json()["streak_summary"]["current_streak"] == 0
            assert today_resp2.json()["streak_summary"]["exp_balance"] == 100

        # Scenario 2 & 3: 30 EXP and 0 EXP on missed day -> reset cleanly, balance never negative
        for initial_exp in (30, 0):
            p = db_session.query(UserLearningProfile).filter_by(user_id=user.id).first()
            p.exp_balance = initial_exp
            p.current_streak = 3
            p.last_activity_local_date = date(2026, 12, 15)
            db_session.commit()
            res = gamification.sync_streak_state(
                user.id, now_utc=datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)
            )
            assert res["profile"].current_streak == 0
            assert res["profile"].exp_balance == initial_exp
    finally:
        app.dependency_overrides.clear()
        _cleanup_l4(db_session, user.id, skill.id)


def test_submit_db_failure_rolls_back_attempt_and_exp_atomically(db_session: Session):
    user, skill, _, tasks = _seed_user_and_many_tasks(db_session, count=2)
    token = create_access_token({"sub": str(user.id), "email": user.email})
    headers = {"Authorization": f"Bearer {token}"}
    good_answer = (
        f"In {skill.display_name}, thread safety uses proper locks and retry guards around concurrency."
    )

    class FailingCommitSession(Session):
        pass

    orig_commit = db_session.commit

    def _fail_once():
        raise RuntimeError("Simulated commit failure")

    app.dependency_overrides[get_db] = lambda: db_session
    try:
        db_session.commit = _fail_once
        with TestClient(app) as client:
            resp = client.post(
                f"/api/v1/learning/tasks/{tasks[0].id}/submit",
                headers=headers,
                json={"user_response": good_answer, "idempotency_key": f"rb_{uuid4().hex[:6]}"},
            )
            assert resp.status_code == 500
    finally:
        db_session.commit = orig_commit
        app.dependency_overrides.clear()

    db_session.expire_all()
    assert db_session.query(LearningTaskAttempt).filter_by(user_id=user.id).count() == 0
    assert db_session.query(ExpTransaction).filter_by(user_id=user.id).count() == 0
    assert db_session.query(LearningDailyActivity).filter_by(user_id=user.id).count() == 0
    _cleanup_l4(db_session, user.id, skill.id)


def test_history_and_preferences_endpoints(db_session: Session):
    user, skill, _, tasks = _seed_user_and_many_tasks(db_session, count=2)
    token = create_access_token({"sub": str(user.id), "email": user.email})
    headers = {"Authorization": f"Bearer {token}"}
    good_answer = (
        f"In {skill.display_name}, thread safety uses proper locks and retry guards around concurrency."
    )

    app.dependency_overrides[get_db] = lambda: db_session
    try:
        with TestClient(app) as client:
            bad_tz = client.patch(
                "/api/v1/learning/preferences",
                headers=headers,
                json={"user_timezone": "Invalid/Zone"},
            )
            assert bad_tz.status_code == 400

            ok_pref = client.patch(
                "/api/v1/learning/preferences",
                headers=headers,
                json={"user_timezone": "+05:30", "auto_streak_protection": False},
            )
            assert ok_pref.status_code == 200
            assert ok_pref.json()["user_timezone"] == "+05:30"
            assert ok_pref.json()["auto_streak_protection"] is False

            client.post(
                f"/api/v1/learning/tasks/{tasks[0].id}/submit",
                headers=headers,
                json={"user_response": good_answer, "idempotency_key": f"hist_{uuid4().hex[:6]}"},
            )
            hist = client.get("/api/v1/learning/history", headers=headers)
            assert hist.status_code == 200
            body = hist.json()
            assert body["streak_summary"]["exp_balance"] == 25
            assert len(body["transactions"]) == 1
            assert len(body["daily_activity"]) == 1
    finally:
        app.dependency_overrides.clear()
        _cleanup_l4(db_session, user.id, skill.id)
