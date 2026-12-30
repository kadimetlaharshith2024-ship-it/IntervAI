"""Tests for progressive Learning Map: Days 1-3 initial, N->N+1 ahead, permanent assigned_day, 100-day expansion."""

from uuid import uuid4

from app.api.v1.endpoints.learning import _compute_genuine_pipeline_flags, ensure_learning_pipeline_for_user
from app.models.interview import InterviewSession
from app.models.learning import DailyLearningTask, UserLearningProfile, UserWeakness
from app.models.skill import Skill
from app.models.user import User
from app.services.learning.plan_service import PlanService


def _make_user_and_skills(db_session, count: int = 3):
    user = User(
        id=uuid4(),
        email=f"prog-{uuid4().hex[:8]}@example.com",
        password_hash="hashed",
        full_name="Progressive Tester",
    )
    db_session.add(user)
    skills = []
    for idx in range(count):
        s = Skill(
            canonical_name=f"prog_skill_{uuid4().hex[:6]}_{idx}",
            display_name=f"ProgSkill{idx}",
            category="Backend",
            tier=1,
        )
        db_session.add(s)
        skills.append(s)
    db_session.commit()
    return user, skills


def _cleanup(db_session, user_id, skill_ids):
    db_session.query(DailyLearningTask).filter_by(user_id=user_id).delete(synchronize_session=False)
    db_session.query(UserWeakness).filter_by(user_id=user_id).delete(synchronize_session=False)
    db_session.query(UserLearningProfile).filter_by(user_id=user_id).delete(synchronize_session=False)
    db_session.query(InterviewSession).filter_by(user_id=user_id).delete(synchronize_session=False)
    db_session.query(User).filter_by(id=user_id).delete(synchronize_session=False)
    if skill_ids:
        db_session.query(Skill).filter(Skill.id.in_(skill_ids)).delete(synchronize_session=False)
    db_session.commit()


def test_initial_3_days_allocated_and_permanent_on_new_interview(db_session):
    user, skills = _make_user_and_skills(db_session, count=3)
    try:
        # 2 weaknesses * 3 steps = 6 backlog tasks
        w1 = UserWeakness(
            user_id=user.id, skill_id=skills[0].id, subtopic_key="topic_a", subtopic_display="Topic A",
            baseline_difficulty=2, baseline_score=40.0, latest_score=40.0, severity_score=60.0, priority_score=80.0,
        )
        w2 = UserWeakness(
            user_id=user.id, skill_id=skills[1].id, subtopic_key="topic_b", subtopic_display="Topic B",
            baseline_difficulty=2, baseline_score=45.0, latest_score=45.0, severity_score=55.0, priority_score=75.0,
        )
        db_session.add_all([w1, w2])
        db_session.commit()

        svc = PlanService(db_session)
        res = svc.build_or_refresh_plan(user.id)
        assert res["created"] == 6
        assert res["allocated_days"] == [1, 2, 3]

        assigned_before = {
            t.assigned_day: t.id
            for t in db_session.query(DailyLearningTask)
            .filter(DailyLearningTask.user_id == user.id, DailyLearningTask.assigned_day.isnot(None))
            .all()
        }
        assert sorted(assigned_before.keys()) == [1, 2, 3]

        # Simulate a second interview introducing a new high-severity weakness
        w3 = UserWeakness(
            user_id=user.id, skill_id=skills[2].id, subtopic_key="topic_c", subtopic_display="Topic C",
            baseline_difficulty=2, baseline_score=20.0, latest_score=20.0, severity_score=80.0, priority_score=100.0,
        )
        db_session.add(w3)
        db_session.commit()

        svc.build_or_refresh_plan(user.id)

        assigned_after = {
            t.assigned_day: t.id
            for t in db_session.query(DailyLearningTask)
            .filter(DailyLearningTask.user_id == user.id, DailyLearningTask.assigned_day.isnot(None))
            .all()
        }
        # Exact task IDs on Days 1, 2, 3 MUST remain identical
        assert assigned_after == assigned_before

        # Progressive lookahead: allocate Day 4 and Day 5 idempotently
        d4_first = svc.allocate_day(user.id, 4)
        d4_second = svc.allocate_day(user.id, 4)
        assert d4_first is not None and d4_second is not None
        assert d4_first.id == d4_second.id
        assert d4_first.assigned_day == 4
    finally:
        _cleanup(db_session, user.id, [s.id for s in skills])


def test_100_day_expansion_at_95_195_295_is_idempotent(db_session):
    user, skills = _make_user_and_skills(db_session, count=1)
    try:
        profile = UserLearningProfile(user_id=user.id, roadmap_displayed_days=100)
        db_session.add(profile)
        db_session.commit()

        svc = PlanService(db_session)
        assert svc.ensure_roadmap_expansion(user.id, 94) == 100
        assert svc.ensure_roadmap_expansion(user.id, 95) == 200
        # Repeated check at 95 must NOT expand again
        assert svc.ensure_roadmap_expansion(user.id, 95) == 200
        assert svc.ensure_roadmap_expansion(user.id, 194) == 200
        assert svc.ensure_roadmap_expansion(user.id, 195) == 300
        assert svc.ensure_roadmap_expansion(user.id, 295) == 400
    finally:
        _cleanup(db_session, user.id, [s.id for s in skills])


def test_completed_weakness_and_failed_weakness_do_not_retrigger_self_heal(db_session):
    user, skills = _make_user_and_skills(db_session, count=2)
    try:
        w_done = UserWeakness(
            user_id=user.id, skill_id=skills[0].id, subtopic_key="done_topic", subtopic_display="Done Topic",
            baseline_difficulty=2, baseline_score=50.0, latest_score=50.0, severity_score=50.0, priority_score=70.0,
            status="IN_PROGRESS", generation_status="GENERATED",
        )
        w_failed = UserWeakness(
            user_id=user.id, skill_id=skills[1].id, subtopic_key="fail_topic", subtopic_display="Fail Topic",
            baseline_difficulty=2, baseline_score=50.0, latest_score=50.0, severity_score=50.0, priority_score=70.0,
            status="OPEN", generation_status="FAILED",
        )
        db_session.add_all([w_done, w_failed])
        db_session.commit()

        res = ensure_learning_pipeline_for_user(db_session, user.id)
        assert res["plan_refreshed"] is False
        assert res["pipeline_pending"] is False

        flags = _compute_genuine_pipeline_flags(db_session, user.id)
        assert flags["evaluation_in_progress"] is False
        assert flags["content_generating"] is False
        assert flags["allocation_pending"] is False
        assert flags["pipeline_pending"] is False
    finally:
        _cleanup(db_session, user.id, [s.id for s in skills])
