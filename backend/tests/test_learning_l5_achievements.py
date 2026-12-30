from datetime import date, datetime, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.v1.endpoints.learning import get_learning_now
from app.core.database import get_db
from app.core.security import create_access_token
from app.main import app
from app.models.interview import InterviewAnswer, InterviewQuestion, InterviewSession
from app.models.learning import (
    DailyLearningTask,
    ExpTransaction,
    LearningDailyActivity,
    UserBadge,
    UserLearningProfile,
    UserWeakness,
)
from app.models.resume import Resume
from app.models.skill import Skill
from app.models.user import User
from app.services.learning.achievement_service import AchievementService
from app.services.learning.gamification_service import GamificationService
from app.services.learning.plan_service import PlanService


def _seed_l5_fixtures(db: Session):
    tag = uuid4().hex[:8]
    user = User(
        id=uuid4(),
        email=f"l5_{tag}@example.com",
        password_hash="hashed",
        full_name=f"L5 User {tag}",
    )
    other = User(
        id=uuid4(),
        email=f"l5_other_{tag}@example.com",
        password_hash="hashed",
        full_name=f"L5 Other {tag}",
    )
    db.add_all([user, other])
    db.flush()

    resume = Resume(id=uuid4(), user_id=user.id, filename=f"l5_{tag}.pdf", raw_text="synthetic")
    db.add(resume)

    skills = []
    for idx in range(7):
        sk = Skill(
            canonical_name=f"l5_skill_{idx}_{tag}",
            display_name=f"SynthSkill{idx}_{tag}",
            category="Backend",
            tier=1,
        )
        skills.append(sk)
    db.add_all(skills)
    db.commit()
    return user, other, resume, skills


def _cleanup_l5(db: Session, user_ids, skill_ids):
    for uid in user_ids:
        u = db.query(User).filter(User.id == uid).first()
        if u is not None:
            db.delete(u)
    db.flush()
    db.query(Skill).filter(Skill.id.in_(skill_ids)).delete(synchronize_session=False)
    db.commit()


def _add_eval_slot(db: Session, session_id, resume_id, pos: int, skill_name: str, diff: int, score: float):
    q = InterviewQuestion(
        id=uuid4(),
        session_id=session_id,
        resume_id=resume_id,
        slot_position=pos,
        slot_type="skill",
        question_type="skills",
        slot_status="READY",
        question_text=f"Q{pos} about {skill_name}?",
        category="Backend",
        difficulty=diff,
        target_entity=skill_name,
    )
    db.add(q)
    db.flush()
    ans = InterviewAnswer(
        id=uuid4(),
        session_id=session_id,
        question_id=q.id,
        candidate_answer=f"Answer {pos}",
        status="EVALUATED",
        overall_score=score,
    )
    db.add(ans)
    db.flush()


def test_broken_streak_keeps_task_queued_and_allows_exp_refill(db_session: Session):
    user, other, _, skills = _seed_l5_fixtures(db_session)
    primary = skills[0]
    token = create_access_token({"sub": str(user.id), "email": user.email})
    headers = {"Authorization": f"Bearer {token}"}

    wk = UserWeakness(
        user_id=user.id,
        skill_id=primary.id,
        subtopic_key="queues",
        subtopic_display="Queues",
        baseline_difficulty=2,
        baseline_score=40.0,
        latest_score=40.0,
        severity_score=60.0,
        priority_score=80.0,
        identified_gaps=["Dead-letter queues and backpressure"],
        status="OPEN",
    )
    db_session.add(wk)
    db_session.commit()
    PlanService(db_session).build_or_refresh_plan(user.id)

    tasks = (
        db_session.query(DailyLearningTask)
        .filter_by(user_id=user.id)
        .order_by(DailyLearningTask.queue_position.asc())
        .all()
    )
    assert len(tasks) == 3

    # User has 4-day streak with 25 EXP (< 50 EXP) and misses Dec 11
    gamification = GamificationService(db_session)
    profile = gamification._get_or_create_profile_locked(user.id)
    gamification._append_exp_transaction(
        profile, 25, "TASK_COMPLETION", None, f"seed25_{uuid4().hex[:6]}", "Seed 25"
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
            today = client.get("/api/v1/learning/today", headers=headers).json()
            assert today["streak_summary"]["current_streak"] == 0
            assert today["streak_summary"]["recoverable_streak"] == 4
            # Broken day's task stays at queue_position = 1 when coming back
            assert today["task"]["id"] == str(tasks[0].id)

            # Complete that returned day's task -> earns +25 EXP (balance becomes 50!) & streak=1
            sub = client.post(
                f"/api/v1/learning/tasks/{tasks[0].id}/submit",
                headers=headers,
                json={
                    "user_response": (
                        f"In {primary.display_name}, dead-letter queues isolate poison messages while backpressure prevents overload."
                    ),
                    "idempotency_key": f"ret_{uuid4().hex[:6]}",
                },
            ).json()
            assert sub["passed"] is True
            assert sub["exp_balance"] == 50
            assert sub["current_streak"] == 1

            # Refill broken streak (-50 EXP) -> restores 4 + today(1) = 5!
            refill = client.post("/api/v1/learning/streak/refill", headers=headers)
            assert refill.status_code == 200
            rb = refill.json()
            assert rb["exp_spent"] == 50
            assert rb["streak_summary"]["exp_balance"] == 0
            assert rb["streak_summary"]["current_streak"] == 5
            assert rb["streak_summary"]["recoverable_streak"] == 0

            # Second refill call returns 400 cleanly
            assert client.post("/api/v1/learning/streak/refill", headers=headers).status_code == 400
    finally:
        app.dependency_overrides.clear()
        _cleanup_l5(db_session, [user.id, other.id], [s.id for s in skills])


def test_weakness_conqueror_requires_comparable_difficulty_and_two_completed_tasks(db_session: Session):
    user, other, resume, skills = _seed_l5_fixtures(db_session)
    target = skills[0]
    try:
        # Baseline weak session S1 at L2 (score 38)
        s1 = InterviewSession(id=uuid4(), user_id=user.id, resume_id=resume.id, status="COMPLETED")
        db_session.add(s1)
        db_session.flush()
        for pos, sk, sc in [
            (1, target, 38.0),
            (2, skills[1], 80.0),
            (3, skills[2], 82.0),
            (4, skills[3], 84.0),
        ]:
            _add_eval_slot(db_session, s1.id, resume.id, pos, sk.canonical_name, 2, sc)

        wk = UserWeakness(
            user_id=user.id,
            skill_id=target.id,
            subtopic_key="locks",
            subtopic_display="Locks",
            source_session_id=s1.id,
            last_source_session_id=s1.id,
            baseline_difficulty=2,
            baseline_score=38.0,
            latest_score=38.0,
            severity_score=62.0,
            priority_score=82.0,
            status="OPEN",
        )
        db_session.add(wk)
        db_session.commit()

        # Only 1 completed task + high score at L2 -> NOT enough (< 2 tasks)
        PlanService(db_session).build_or_refresh_plan(user.id, steps_per_weakness=2, max_queue_size=4)
        tasks = db_session.query(DailyLearningTask).filter_by(user_id=user.id).all()
        tasks[0].status = "COMPLETED"
        db_session.commit()

        s2 = InterviewSession(id=uuid4(), user_id=user.id, resume_id=resume.id, status="COMPLETED")
        db_session.add(s2)
        db_session.flush()
        for pos, sk, sc in [(1, target, 85.0), (2, skills[1], 80.0), (3, skills[2], 80.0), (4, skills[3], 80.0)]:
            _add_eval_slot(db_session, s2.id, resume.id, pos, sk.canonical_name, 2, sc)
        db_session.commit()
        assert AchievementService(db_session).evaluate_improvements_for_session(s2.id)["awarded"] == []

        # Complete 2nd task, then pass an EASIER L1 interview (< L2 baseline) -> STILL blocked!
        tasks[1].status = "COMPLETED"
        db_session.commit()

        s3 = InterviewSession(id=uuid4(), user_id=user.id, resume_id=resume.id, status="COMPLETED")
        db_session.add(s3)
        db_session.flush()
        for pos, sk, sc in [(1, target, 88.0), (2, skills[1], 80.0), (3, skills[2], 80.0), (4, skills[3], 80.0)]:
            _add_eval_slot(db_session, s3.id, resume.id, pos, sk.canonical_name, 1, sc)
        db_session.commit()
        assert AchievementService(db_session).evaluate_improvements_for_session(s3.id)["awarded"] == []

        # Comparable L2 interview scoring 84 (+46 gain) -> UNLOCKS badge + 150 EXP once!
        s4 = InterviewSession(id=uuid4(), user_id=user.id, resume_id=resume.id, status="COMPLETED")
        db_session.add(s4)
        db_session.flush()
        for pos, sk, sc in [(1, target, 84.0), (2, skills[1], 80.0), (3, skills[2], 80.0), (4, skills[3], 80.0)]:
            _add_eval_slot(db_session, s4.id, resume.id, pos, sk.canonical_name, 2, sc)
        db_session.commit()
        res_s4 = AchievementService(db_session).evaluate_improvements_for_session(s4.id)
        assert len(res_s4["awarded"]) == 1
        assert res_s4["awarded"][0]["badge_code"] == "WEAKNESS_CONQUEROR"
        assert res_s4["awarded"][0]["exp_awarded"] == 150

        profile = db_session.query(UserLearningProfile).filter_by(user_id=user.id).first()
        assert profile.exp_balance == 150
        assert db_session.query(UserBadge).filter_by(user_id=user.id).count() == 1
    finally:
        _cleanup_l5(db_session, [user.id, other.id], [s.id for s in skills])


def test_many_weaknesses_allocate_consecutively_up_to_20_days_and_peers_api(db_session: Session):
    user, other, resume, skills = _seed_l5_fixtures(db_session)
    token = create_access_token({"sub": str(user.id), "email": user.email})
    headers = {"Authorization": f"Bearer {token}"}

    for idx, sk in enumerate(skills):
        db_session.add(
            UserWeakness(
                user_id=user.id,
                skill_id=sk.id,
                subtopic_key=f"gap_{idx}",
                subtopic_display=f"Gap {idx}",
                baseline_difficulty=2,
                baseline_score=40.0 + idx,
                latest_score=40.0 + idx,
                severity_score=60.0 - idx,
                priority_score=80.0 - idx,
                status="OPEN",
            )
        )
    db_session.commit()

    plan_res = PlanService(db_session).build_or_refresh_plan(user.id)
    assert plan_res["created"] == 21
    assert plan_res["total_queued"] == 21

    s_done = InterviewSession(id=uuid4(), user_id=user.id, resume_id=resume.id, status="COMPLETED")
    db_session.add(s_done)
    db_session.commit()

    app.dependency_overrides[get_db] = lambda: db_session
    try:
        with TestClient(app) as client:
            peers_resp = client.get("/api/v1/learning/peers", headers=headers)
            assert peers_resp.status_code == 200
            pb = peers_resp.json()
            assert pb["max_nodes"] == 21
            assert pb["current_user_day"] == 1
            assert isinstance(pb["peers"], list)
            assert all("@" not in p["label"] for p in pb["peers"])

            sum_resp = client.get(f"/api/v1/learning/session-summary/{s_done.id}", headers=headers)
            assert sum_resp.status_code == 200
            assert sum_resp.json()["queue_total"] == 21
    finally:
        app.dependency_overrides.clear()
        _cleanup_l5(db_session, [user.id, other.id], [s.id for s in skills])
