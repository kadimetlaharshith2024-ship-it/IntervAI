from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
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


def _create_temp_user(db: Session) -> User:
    tag = uuid4().hex[:8]
    user = User(
        id=uuid4(),
        email=f"l0_{tag}@example.com",
        password_hash="hashed",
        full_name=f"L0 User {tag}",
    )
    db.add(user)
    db.flush()
    return user


def _create_temp_skill(db: Session) -> Skill:
    tag = uuid4().hex[:8]
    skill = Skill(
        canonical_name=f"l0_skill_{tag}",
        display_name=f"L0Skill_{tag}",
        category="Backend",
        tier=1,
    )
    db.add(skill)
    db.flush()
    return skill


def test_learning_config_defaults():
    assert settings.LEARNING_TASK_PASS_SCORE == 55.0
    assert settings.STREAK_PROTECTION_COST_EXP == 50
    assert settings.EXP_TASK_BASE == 25
    assert settings.EXP_IMPROVEMENT_BADGE == 150
    assert settings.LEARNING_MAX_PROMPT_WORDS == 35
    assert 10 in settings.STREAK_MILESTONE_REWARDS
    assert 100 in settings.STREAK_MILESTONE_REWARDS


def test_profile_non_negative_constraints(db_session: Session):
    user_neg_exp = _create_temp_user(db_session)
    db_session.add(UserLearningProfile(user_id=user_neg_exp.id, exp_balance=-1))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    user_neg_streak = _create_temp_user(db_session)
    db_session.add(UserLearningProfile(user_id=user_neg_streak.id, exp_balance=0, current_streak=-1))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_exp_transaction_unique_idempotency_and_non_negative_balance(db_session: Session):
    user = _create_temp_user(db_session)
    idem = f"idem_{uuid4().hex[:8]}"
    db_session.add(
        ExpTransaction(
            user_id=user.id,
            delta_exp=25,
            balance_after=25,
            tx_type="TASK_COMPLETION",
            idempotency_key=idem,
            description="Completed task",
        )
    )
    db_session.flush()

    db_session.add(
        ExpTransaction(
            user_id=user.id,
            delta_exp=25,
            balance_after=50,
            tx_type="TASK_COMPLETION",
            idempotency_key=idem,
            description="Duplicate credit attempt",
        )
    )
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    user2 = _create_temp_user(db_session)
    db_session.add(
        ExpTransaction(
            user_id=user2.id,
            delta_exp=-60,
            balance_after=-10,
            tx_type="STREAK_PROTECTION_SPEND",
            idempotency_key=f"neg_{uuid4().hex[:8]}",
            description="Invalid negative balance",
        )
    )
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_weakness_and_daily_activity_uniqueness(db_session: Session):
    user = _create_temp_user(db_session)
    skill = _create_temp_skill(db_session)

    db_session.add(
        UserWeakness(
            user_id=user.id,
            skill_id=skill.id,
            subtopic_key="hashmap",
            subtopic_display="HashMap",
            baseline_score=40.0,
            latest_score=40.0,
            severity_score=60.0,
            priority_score=70.0,
        )
    )
    db_session.flush()

    db_session.add(
        UserWeakness(
            user_id=user.id,
            skill_id=skill.id,
            subtopic_key="hashmap",
            subtopic_display="HashMap",
            baseline_score=45.0,
            latest_score=45.0,
            severity_score=55.0,
            priority_score=65.0,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    user2 = _create_temp_user(db_session)
    today_local = date(2026, 12, 22)
    db_session.add(
        LearningDailyActivity(
            user_id=user2.id,
            activity_local_date=today_local,
            activity_type="COMPLETED",
            streak_cycle_id=1,
            streak_day_number=1,
            exp_delta=25,
        )
    )
    db_session.flush()

    db_session.add(
        LearningDailyActivity(
            user_id=user2.id,
            activity_local_date=today_local,
            activity_type="PROTECTED",
            streak_cycle_id=1,
            streak_day_number=1,
            exp_delta=-50,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_user_badge_unique_code_and_context(db_session: Session):
    user = _create_temp_user(db_session)
    db_session.add_all([
        UserBadge(
            user_id=user.id,
            badge_code="WEAKNESS_CONQUEROR",
            badge_name="Weakness Conqueror",
            category="IMPROVEMENT",
            context_key="skill:1",
            metadata_json={},
        ),
        UserBadge(
            user_id=user.id,
            badge_code="WEAKNESS_CONQUEROR",
            badge_name="Weakness Conqueror",
            category="IMPROVEMENT",
            context_key="skill:2",
            metadata_json={},
        ),
    ])
    db_session.flush()

    db_session.add(
        UserBadge(
            user_id=user.id,
            badge_code="WEAKNESS_CONQUEROR",
            badge_name="Weakness Conqueror",
            category="IMPROVEMENT",
            context_key="skill:1",
            metadata_json={},
        )
    )
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_daily_task_partial_idempotency_and_user_cascade(db_session: Session):
    user = _create_temp_user(db_session)
    skill = _create_temp_skill(db_session)

    profile = UserLearningProfile(user_id=user.id, exp_balance=100, current_streak=3)
    weakness = UserWeakness(
        user_id=user.id,
        skill_id=skill.id,
        subtopic_key="indexing",
        subtopic_display="Indexing",
        baseline_score=42.0,
        latest_score=42.0,
        severity_score=58.0,
        priority_score=68.0,
    )
    db_session.add_all([profile, weakness])
    db_session.flush()

    t1 = DailyLearningTask(
        user_id=user.id,
        weakness_id=weakness.id,
        skill_id=skill.id,
        queue_position=1,
        task_family="core_mechanism",
        subtopic_key="indexing",
        title="Indexing Basics",
        teaching_paragraph_1="B-tree indexes keep keys sorted in balanced pages.",
        teaching_paragraph_2="Sorted keys allow logarithmic lookups instead of full scans.",
        mcq_questions=[{"question": "Why do B-tree indexes speed up equality lookups?", "options": ["A", "B", "C", "D"], "correct_index": 0, "explanation": "Sorted keys."}],
        expected_key_points=["sorted keys", "logarithmic lookup"],
        normalized_hash=uuid4().hex,
        idempotency_key=None,
    )
    t2 = DailyLearningTask(
        user_id=user.id,
        weakness_id=weakness.id,
        skill_id=skill.id,
        queue_position=2,
        task_family="practical_usage",
        subtopic_key="indexing",
        title="Composite Index Order",
        teaching_paragraph_1="Composite indexes store columns in left-to-right order.",
        teaching_paragraph_2="Queries matching the leading column prefix use the index efficiently.",
        mcq_questions=[{"question": "How does column order affect a composite B-tree index?", "options": ["A", "B", "C", "D"], "correct_index": 0, "explanation": "Leftmost prefix."}],
        expected_key_points=["leftmost prefix"],
        normalized_hash=uuid4().hex,
        idempotency_key=None,
    )
    db_session.add_all([t1, t2])
    db_session.flush()

    attempt = LearningTaskAttempt(
        task_id=t1.id,
        user_id=user.id,
        attempt_number=1,
        user_response="Sorted B-tree nodes avoid full table scans.",
        score=80.0,
        passed=True,
        feedback="Good answer.",
        missing_points=[],
    )
    tx = ExpTransaction(
        user_id=user.id,
        delta_exp=25,
        balance_after=125,
        tx_type="TASK_COMPLETION",
        reference_id=str(t1.id),
        idempotency_key=f"tx_{uuid4().hex[:8]}",
        description="Task 1",
    )
    act = LearningDailyActivity(
        user_id=user.id,
        activity_local_date=date(2026, 12, 22),
        activity_type="COMPLETED",
        streak_cycle_id=1,
        streak_day_number=3,
        task_id=t1.id,
        exp_delta=25,
    )
    badge = UserBadge(
        user_id=user.id,
        badge_code="STREAK_10",
        badge_name="Consistency Starter",
        category="STREAK_MILESTONE",
        context_key="cycle:1",
        metadata_json={},
    )
    db_session.add_all([attempt, tx, act, badge])
    db_session.flush()

    uid = user.id
    db_session.delete(user)
    db_session.flush()

    assert db_session.query(UserLearningProfile).filter_by(user_id=uid).count() == 0
    assert db_session.query(UserWeakness).filter_by(user_id=uid).count() == 0
    assert db_session.query(DailyLearningTask).filter_by(user_id=uid).count() == 0
    assert db_session.query(LearningTaskAttempt).filter_by(user_id=uid).count() == 0
    assert db_session.query(ExpTransaction).filter_by(user_id=uid).count() == 0
    assert db_session.query(LearningDailyActivity).filter_by(user_id=uid).count() == 0
    assert db_session.query(UserBadge).filter_by(user_id=uid).count() == 0
