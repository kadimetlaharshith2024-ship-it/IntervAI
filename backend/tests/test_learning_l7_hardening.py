from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import time
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import get_db
from app.core.security import create_access_token
from app.main import app
from app.models.learning import (
    DailyLearningTask,
    ExpTransaction,
    LearningDailyActivity,
    UserBadge,
    UserLearningProfile,
    UserWeakness,
)
from app.models.skill import Skill
from app.models.user import User
from app.services.learning.gamification_service import (
    GamificationService,
    compute_study_local_date,
)
from app.services.learning.plan_service import PlanService


def _seed_l7(db: Session):
    tag = uuid4().hex[:8]
    user = User(
        id=uuid4(),
        email=f"l7_{tag}@example.com",
        password_hash="hashed",
        full_name=f"L7 User {tag}",
    )
    skill = Skill(
        canonical_name=f"l7_skill_{tag}",
        display_name=f"SynthGraph_{tag}",
        category="Backend",
        tier=1,
    )
    db.add_all([user, skill])
    db.flush()

    wk = UserWeakness(
        user_id=user.id,
        skill_id=skill.id,
        subtopic_key="traversal",
        subtopic_display="Traversal",
        baseline_difficulty=2,
        baseline_score=40.0,
        latest_score=40.0,
        severity_score=60.0,
        priority_score=80.0,
        identified_gaps=["BFS queue bounds and cycle visited set"],
        status="OPEN",
    )
    db.add(wk)
    db.commit()
    return user, skill, wk


def _cleanup_l7(db: Session, user_id, skill_id: int):
    u = db.query(User).filter(User.id == user_id).first()
    if u is not None:
        db.delete(u)
        db.flush()
    db.query(Skill).filter(Skill.id == skill_id).delete(synchronize_session=False)
    db.commit()


def test_concurrent_task_credit_and_custom_badge_prevent_double_exp(db_session: Session):
    user, skill, wk = _seed_l7(db_session)
    SessionLocal = sessionmaker(bind=db_session.get_bind(), autocommit=False, autoflush=False)
    PlanService(db_session).build_or_refresh_plan(user.id, steps_per_weakness=1, max_queue_size=1)
    task = db_session.query(DailyLearningTask).filter_by(user_id=user.id).first()
    task_id = task.id
    user_id = user.id
    now_fixed = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)

    def _credit_task_worker():
        worker_db = SessionLocal()
        try:
            t_row = worker_db.query(DailyLearningTask).filter_by(id=task_id).first()
            GamificationService(worker_db).record_task_completion(
                user_id, t_row, now_utc=now_fixed
            )
            worker_db.commit()
        finally:
            worker_db.close()

    def _award_badge_worker():
        worker_db = SessionLocal()
        try:
            GamificationService(worker_db).credit_custom_badge(
                user_id=user_id,
                badge_code="WEAKNESS_CONQUEROR",
                badge_name="Traversal Conqueror",
                category="IMPROVEMENT",
                context_key=f"skill:{skill.id}",
                bonus_exp=150,
            )
            worker_db.commit()
        finally:
            worker_db.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_credit_task_worker)
            f2 = pool.submit(_credit_task_worker)
            f1.result()
            f2.result()

        with ThreadPoolExecutor(max_workers=2) as pool:
            b1 = pool.submit(_award_badge_worker)
            b2 = pool.submit(_award_badge_worker)
            b1.result()
            b2.result()

        db_session.expire_all()
        profile = db_session.query(UserLearningProfile).filter_by(user_id=user.id).first()
        assert profile.exp_balance == 175  # Strictly 25 + 150 (no double award)
        assert profile.current_streak == 1
        assert db_session.query(LearningDailyActivity).filter_by(user_id=user.id).count() == 1
        assert db_session.query(ExpTransaction).filter_by(user_id=user.id).count() == 2
        assert db_session.query(UserBadge).filter_by(user_id=user.id).count() == 1
    finally:
        _cleanup_l7(db_session, user.id, skill.id)


def test_midnight_and_cutoff_transitions_ist_vs_utc():
    # 2026-12-22 23:55 IST (18:25 UTC) -> study date Dec 22
    assert compute_study_local_date(datetime(2026, 12, 22, 18, 25, tzinfo=timezone.utc), "Asia/Kolkata", 3) == datetime(2026, 12, 22).date()
    # 2026-12-23 00:15 IST (18:45 UTC) -> before 03:00 grace cutoff -> still Dec 22
    assert compute_study_local_date(datetime(2026, 12, 22, 18, 45, tzinfo=timezone.utc), "Asia/Kolkata", 3) == datetime(2026, 12, 22).date()
    # 2026-12-23 02:59 IST (21:29 UTC) -> still Dec 22
    assert compute_study_local_date(datetime(2026, 12, 22, 21, 29, tzinfo=timezone.utc), "Asia/Kolkata", 3) == datetime(2026, 12, 22).date()
    # 2026-12-23 03:00 IST (21:30 UTC) -> rolls cleanly into Dec 23
    assert compute_study_local_date(datetime(2026, 12, 22, 21, 30, tzinfo=timezone.utc), "Asia/Kolkata", 3) == datetime(2026, 12, 23).date()
    # UTC user at 21:30 UTC is still Dec 22 in UTC (03:00 IST in Kolkata)
    assert compute_study_local_date(datetime(2026, 12, 22, 21, 30, tzinfo=timezone.utc), "UTC", 3) == datetime(2026, 12, 22).date()
    assert compute_study_local_date(datetime(2026, 12, 23, 3, 0, tzinfo=timezone.utc), "UTC", 3) == datetime(2026, 12, 23).date()


def test_read_endpoints_fast_and_zero_llm_calls(db_session: Session):
    user, skill, _ = _seed_l7(db_session)
    PlanService(db_session).build_or_refresh_plan(user.id, steps_per_weakness=20, max_queue_size=20)
    gamification = GamificationService(db_session)
    profile = gamification._get_or_create_profile_locked(user.id)
    for i in range(60):
        gamification._append_exp_transaction(
            profile, 10, "TASK_COMPLETION", None, f"l7_tx_{user.id}_{i}", f"Tx {i}"
        )
    db_session.commit()

    token = create_access_token({"sub": str(user.id), "email": user.email})
    headers = {"Authorization": f"Bearer {token}"}

    app.dependency_overrides[get_db] = lambda: db_session
    try:
        with TestClient(app) as client:
            with patch("app.services.llm.factory.get_llm_provider") as mock_llm:
                # Warmup one request, then verify warmed reads are fast and make zero LLM calls
                client.get("/api/v1/learning/today", headers=headers)

                t0 = time.perf_counter()
                r_today = client.get("/api/v1/learning/today", headers=headers)
                dt_today_ms = (time.perf_counter() - t0) * 1000.0

                t1 = time.perf_counter()
                r_hist = client.get("/api/v1/learning/history", headers=headers)
                dt_hist_ms = (time.perf_counter() - t1) * 1000.0

                assert r_today.status_code == 200
                assert r_hist.status_code == 200
                assert dt_today_ms < 250.0
                assert dt_hist_ms < 250.0
                assert mock_llm.call_count == 0
    finally:
        app.dependency_overrides.clear()
        _cleanup_l7(db_session, user.id, skill.id)
