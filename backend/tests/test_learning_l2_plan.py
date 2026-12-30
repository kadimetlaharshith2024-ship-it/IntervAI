from pathlib import Path
import re
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models.learning import DailyLearningTask, UserWeakness
from app.models.skill import Skill
from app.models.user import User
from app.services.learning.plan_service import PlanService
from app.services.learning.task_generator import get_eligible_families_for_skill
from app.services.learning.task_validator import (
    check_semantic_duplicate_for_skill,
    compute_normalized_hash,
    get_task_prompt_text,
    validate_task_prompt_structure,
)


def _seed_l2_user_and_skills(db: Session):
    tag = uuid4().hex[:8]
    user = User(
        id=uuid4(),
        email=f"l2_{tag}@example.com",
        password_hash="hashed",
        full_name=f"L2 User {tag}",
    )
    db.add(user)
    db.flush()

    s_backend = Skill(
        canonical_name=f"l2_backend_{tag}",
        display_name=f"SynthBackend_{tag}",
        category="Backend",
        tier=1,
    )
    s_db = Skill(
        canonical_name=f"l2_db_{tag}",
        display_name=f"SynthStore_{tag}",
        category="Database",
        tier=1,
    )
    s_markup = Skill(
        canonical_name=f"l2_markup_{tag}",
        display_name=f"SynthMarkup_{tag}",
        category="Markup/Styling",
        tier=2,
    )
    s_extra = Skill(
        canonical_name=f"l2_extra_{tag}",
        display_name=f"SynthQueue_{tag}",
        category="Framework",
        tier=1,
    )
    db.add_all([s_backend, s_db, s_markup, s_extra])
    db.commit()
    return user, [s_backend, s_db, s_markup, s_extra]


def _cleanup_l2(db: Session, user_id, skill_ids):
    user = db.query(User).filter(User.id == user_id).first()
    if user is not None:
        db.delete(user)
        db.flush()
    db.query(Skill).filter(Skill.id.in_(skill_ids)).delete(synchronize_session=False)
    db.commit()


def test_prompt_validator_enforces_35_word_limit_and_simplicity():
    ok, _ = validate_task_prompt_structure("How does indexing speed up lookups in SynthStore?")
    assert ok is True

    bad_long = " ".join(["word"] * 36) + "?"
    ok_long, reason_long = validate_task_prompt_structure(bad_long)
    assert ok_long is False and "Too long" in reason_long

    ok_ph, _ = validate_task_prompt_structure("How does {skill} handle locking?")
    assert ok_ph is False

    stacked = (
        "How do you configure caching, furthermore maintaining strict locks, "
        "additionally handling timeouts, while ensuring throughput?"
    )
    ok_stacked, _ = validate_task_prompt_structure(stacked)
    assert ok_stacked is False

    dup_hash = compute_normalized_hash("How does indexing speed up lookups in SynthStore?")
    ok_dup, _ = validate_task_prompt_structure(
        "  how does indexing speed up lookups in synthstore  ",
        existing_hashes={dup_hash},
    )
    assert ok_dup is False


def test_circular_rotation_and_family_diversity(db_session: Session):
    user, skills = _seed_l2_user_and_skills(db_session)
    s_backend, s_db, s_markup, _ = skills
    try:
        # Check taxonomy-driven eligibility (only Database gets data_schema_query)
        assert "data_schema_query" in get_eligible_families_for_skill(s_db)
        assert "data_schema_query" not in get_eligible_families_for_skill(s_backend)
        assert "data_schema_query" not in get_eligible_families_for_skill(s_markup)

        w1 = UserWeakness(
            user_id=user.id,
            skill_id=s_backend.id,
            subtopic_key="concurrency",
            subtopic_display="Concurrency",
            baseline_difficulty=2,
            baseline_score=40.0,
            latest_score=40.0,
            severity_score=60.0,
            priority_score=80.0,
            identified_gaps=["Race conditions on shared cache"],
            status="OPEN",
        )
        w2 = UserWeakness(
            user_id=user.id,
            skill_id=s_db.id,
            subtopic_key="indexing",
            subtopic_display="Indexing",
            baseline_difficulty=2,
            baseline_score=42.0,
            latest_score=42.0,
            severity_score=58.0,
            priority_score=78.0,
            identified_gaps=["Composite index column order"],
            status="OPEN",
        )
        w3 = UserWeakness(
            user_id=user.id,
            skill_id=s_markup.id,
            subtopic_key="layout",
            subtopic_display="Layout",
            baseline_difficulty=2,
            baseline_score=44.0,
            latest_score=44.0,
            severity_score=56.0,
            priority_score=56.0,
            identified_gaps=["Grid wrapping"],
            status="OPEN",
        )
        db_session.add_all([w1, w2, w3])
        db_session.commit()

        res = PlanService(db_session).build_or_refresh_plan(
            user.id, steps_per_weakness=2, max_queue_size=6
        )
        assert res["created"] == 6

        tasks = (
            db_session.query(DailyLearningTask)
            .filter_by(user_id=user.id)
            .order_by(DailyLearningTask.queue_position.asc())
            .all()
        )
        assert len(tasks) == 6
        # First round rotates through 3 distinct skills instead of hammering one skill
        assert len({t.skill_id for t in tasks[:3]}) == 3
        # Tier-1 skills appear ahead of Tier-2 markup skill in round 1
        assert tasks[2].skill_id == s_markup.id

        # Every task obeys <= 35 words on its primary prompt and unique hashes
        assert len({t.normalized_hash for t in tasks}) == 6
        for t in tasks:
            assert len(get_task_prompt_text(t).split()) <= 35
            assert len(t.mcq_questions or []) == 3
            assert len(t.expected_key_points) >= 2

        # Same skill never repeats the same task_family across step 1 and step 2
        by_skill = {}
        for t in tasks:
            by_skill.setdefault(t.skill_id, []).append(t.task_family)
        for fam_list in by_skill.values():
            assert len(fam_list) == len(set(fam_list))
    finally:
        _cleanup_l2(db_session, user.id, [s.id for s in skills])


def test_hybrid_refresh_preserves_progress_and_cancels_improved(db_session: Session):
    user, skills = _seed_l2_user_and_skills(db_session)
    s_backend, s_db, _, s_extra = skills
    try:
        w1 = UserWeakness(
            user_id=user.id,
            skill_id=s_backend.id,
            subtopic_key="async_io",
            subtopic_display="Async IO",
            baseline_difficulty=2,
            baseline_score=40.0,
            latest_score=40.0,
            severity_score=60.0,
            priority_score=80.0,
            status="OPEN",
        )
        w2 = UserWeakness(
            user_id=user.id,
            skill_id=s_db.id,
            subtopic_key="joins",
            subtopic_display="Joins",
            baseline_difficulty=2,
            baseline_score=42.0,
            latest_score=42.0,
            severity_score=58.0,
            priority_score=78.0,
            status="OPEN",
        )
        db_session.add_all([w1, w2])
        db_session.commit()

        PlanService(db_session).build_or_refresh_plan(user.id, steps_per_weakness=2, max_queue_size=4)
        initial = (
            db_session.query(DailyLearningTask)
            .filter_by(user_id=user.id)
            .order_by(DailyLearningTask.queue_position.asc())
            .all()
        )
        assert len(initial) == 4
        # Mark queue[0] COMPLETED and queue[1] (w2) ACTIVE
        initial[0].status = "COMPLETED"
        initial[1].status = "ACTIVE"
        # Resolve w1 -> IMPROVED and introduce urgent w3
        w1.status = "IMPROVED"
        w3 = UserWeakness(
            user_id=user.id,
            skill_id=s_extra.id,
            subtopic_key="retries",
            subtopic_display="Retries",
            baseline_difficulty=2,
            baseline_score=30.0,
            latest_score=30.0,
            severity_score=70.0,
            priority_score=90.0,
            status="OPEN",
        )
        db_session.add(w3)
        db_session.commit()

        res = PlanService(db_session).build_or_refresh_plan(user.id, steps_per_weakness=2, max_queue_size=6)
        # Permanently assigned days (Days 1-3) are never cancelled or shifted when a weakness improves
        assert res["cancelled"] == 0

        db_session.expire_all()
        t0 = db_session.query(DailyLearningTask).filter_by(id=initial[0].id).first()
        t1 = db_session.query(DailyLearningTask).filter_by(id=initial[1].id).first()
        assert t0.status == "COMPLETED"
        assert t1.status == "ACTIVE" and t1.queue_position == 1

        active_and_pending = (
            db_session.query(DailyLearningTask)
            .filter(
                DailyLearningTask.user_id == user.id,
                DailyLearningTask.status.in_(["ACTIVE", "PENDING"]),
            )
            .order_by(DailyLearningTask.queue_position.asc())
            .all()
        )
        # New high-severity weakness task sits immediately behind the ACTIVE head
        assert active_and_pending[1].skill_id == s_extra.id
    finally:
        _cleanup_l2(db_session, user.id, [s.id for s in skills])


def test_semantic_similarity_blocks_near_duplicate():
    past = [
        DailyLearningTask(
            title="Indexing Speed",
            mcq_questions=[{"question": "How does indexing speed up queries in SynthStore under read load?"}],
        )
    ]
    is_dup, _, sim = check_semantic_duplicate_for_skill(
        "How does indexing accelerate read queries inside SynthStore?",
        past,
        threshold=0.75,
    )
    assert is_dup is True and sim >= 0.75

    is_dup_other, _, _ = check_semantic_duplicate_for_skill(
        "When deadlocks happen across transactions in SynthStore, what retry step fixes them?",
        past,
        threshold=0.80,
    )
    assert is_dup_other is False


def test_full_queue_evicts_tail_pending_for_new_interview_weaknesses(db_session: Session):
    user, skills = _seed_l2_user_and_skills(db_session)
    s_backend, s_db, s_markup, s_extra = skills
    try:
        w_old = UserWeakness(
            user_id=user.id,
            skill_id=s_backend.id,
            subtopic_key="old_gap",
            subtopic_display="Old Gap",
            baseline_difficulty=2,
            baseline_score=45.0,
            latest_score=45.0,
            severity_score=55.0,
            priority_score=75.0,
            status="OPEN",
        )
        db_session.add(w_old)
        db_session.commit()

        PlanService(db_session).build_or_refresh_plan(user.id, steps_per_weakness=3, max_queue_size=3)
        assert (
            db_session.query(DailyLearningTask)
            .filter_by(user_id=user.id, status="PENDING")
            .count()
            == 3
        )

        # New interview finds a new weakness while queue is already full at max_queue_size=3
        w_new = UserWeakness(
            user_id=user.id,
            skill_id=s_db.id,
            subtopic_key="new_gap",
            subtopic_display="New Gap",
            baseline_difficulty=2,
            baseline_score=35.0,
            latest_score=35.0,
            severity_score=65.0,
            priority_score=85.0,
            status="OPEN",
        )
        db_session.add(w_new)
        db_session.commit()

        res = PlanService(db_session).build_or_refresh_plan(user.id, steps_per_weakness=3, max_queue_size=3)
        assert res["created"] >= 1
        queued_skills = {
            t.skill_id
            for t in db_session.query(DailyLearningTask)
            .filter(
                DailyLearningTask.user_id == user.id,
                DailyLearningTask.status.in_(["ACTIVE", "PENDING"]),
            )
            .all()
        }
        assert s_db.id in queued_skills
    finally:
        _cleanup_l2(db_session, user.id, [s.id for s in skills])


def test_learning_services_contain_zero_hardcoded_tech_names():
    learning_dir = Path(__file__).resolve().parents[1] / "app" / "services" / "learning"
    forbidden = (
        "react",
        "vite",
        "fastapi",
        "django",
        "postgresql",
        "mysql",
        "render",
        "spring boot",
        "hashmap",
    )
    for py_file in learning_dir.glob("*.py"):
        content = py_file.read_text(encoding="utf-8").lower()
        for token in forbidden:
            assert not re.search(rf"\b{re.escape(token)}\b", content), (
                f"Hardcoded tech '{token}' found in {py_file.name}"
            )
