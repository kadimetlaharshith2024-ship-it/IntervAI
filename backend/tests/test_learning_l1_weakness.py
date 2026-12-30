from unittest.mock import patch
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models.interview import InterviewAnswer, InterviewQuestion, InterviewSession
from app.models.learning import UserWeakness
from app.models.resume import Resume
from app.models.skill import Skill, SkillAlias
from app.models.user import User
from app.services.background_evaluation import evaluate_session_batch
from app.services.learning.weakness_service import WeaknessService


def _seed_user_resume_and_skills(db: Session):
    tag = uuid4().hex[:8]
    user = User(
        id=uuid4(),
        email=f"l1_{tag}@example.com",
        password_hash="hashed",
        full_name=f"L1 User {tag}",
    )
    db.add(user)
    db.flush()

    resume = Resume(
        id=uuid4(),
        user_id=user.id,
        filename=f"l1_{tag}.pdf",
        raw_text="synthetic",
    )
    db.add(resume)

    core_skill = Skill(
        canonical_name=f"l1_core_{tag}",
        display_name=f"L1Core_{tag}",
        category="Backend",
        tier=1,
    )
    tier2_skill = Skill(
        canonical_name=f"l1_markup_{tag}",
        display_name=f"L1Markup_{tag}",
        category="Markup/Styling",
        tier=2,
    )
    strong_skill = Skill(
        canonical_name=f"l1_strong_{tag}",
        display_name=f"L1Strong_{tag}",
        category="Database",
        tier=1,
    )
    other_skill = Skill(
        canonical_name=f"l1_other_{tag}",
        display_name=f"L1Other_{tag}",
        category="Framework",
        tier=1,
    )
    db.add_all([core_skill, tier2_skill, strong_skill, other_skill])
    db.flush()

    alias = SkillAlias(alias=f"l1_core_alias_{tag}", skill_id=core_skill.id)
    db.add(alias)
    db.commit()
    return user, resume, [core_skill, tier2_skill, strong_skill, other_skill], alias


def _cleanup(db: Session, user_id, skill_ids):
    user = db.query(User).filter(User.id == user_id).first()
    if user is not None:
        db.delete(user)
        db.flush()
    db.query(Skill).filter(Skill.id.in_(skill_ids)).delete(synchronize_session=False)
    db.commit()


def _add_slot_answer(
    db: Session,
    session_id,
    resume_id,
    slot_pos: int,
    entity_name: str,
    category: str,
    difficulty: int,
    score: float,
    gaps=None,
    status: str = "EVALUATED",
):
    q = InterviewQuestion(
        id=uuid4(),
        session_id=session_id,
        resume_id=resume_id,
        slot_position=slot_pos,
        slot_type="skill",
        question_type="skills",
        slot_status="READY",
        question_text=f"Question {slot_pos} on {entity_name}?",
        category=category,
        difficulty=difficulty,
        target_entity=entity_name,
    )
    db.add(q)
    db.flush()
    ans = InterviewAnswer(
        id=uuid4(),
        session_id=session_id,
        question_id=q.id,
        candidate_answer=f"Answer {slot_pos}",
        status=status,
        overall_score=score if status == "EVALUATED" else None,
        identified_gaps=gaps or [],
        missing_concepts=[],
    )
    db.add(ans)
    db.flush()
    return q, ans


def test_abandoned_and_incomplete_sessions_rejected(db_session: Session):
    user, resume, skills, _ = _seed_user_resume_and_skills(db_session)
    svc = WeaknessService(db_session)
    try:
        abandoned = InterviewSession(
            id=uuid4(), user_id=user.id, resume_id=resume.id, status="ABANDONED"
        )
        db_session.add(abandoned)
        db_session.flush()
        for i in range(4):
            _add_slot_answer(
                db_session, abandoned.id, resume.id, i + 1, skills[0].canonical_name, "Backend", 2, 30.0
            )
        db_session.commit()

        res_ab = svc.extract_and_upsert_from_session(abandoned.id)
        assert res_ab["skipped"] is True
        assert db_session.query(UserWeakness).filter_by(user_id=user.id).count() == 0

        too_few = InterviewSession(
            id=uuid4(), user_id=user.id, resume_id=resume.id, status="COMPLETED"
        )
        db_session.add(too_few)
        db_session.flush()
        for i in range(3):
            _add_slot_answer(
                db_session, too_few.id, resume.id, i + 1, skills[0].canonical_name, "Backend", 2, 30.0
            )
        db_session.commit()

        res_few = svc.extract_and_upsert_from_session(too_few.id)
        assert res_few["skipped"] is True
        assert db_session.query(UserWeakness).filter_by(user_id=user.id).count() == 0
    finally:
        _cleanup(db_session, user.id, [s.id for s in skills])


def test_alias_resolution_tier_priority_and_idempotency(db_session: Session):
    user, resume, skills, alias = _seed_user_resume_and_skills(db_session)
    core_skill, tier2_skill, strong_skill, other_skill = skills
    svc = WeaknessService(db_session)
    try:
        sess = InterviewSession(
            id=uuid4(), user_id=user.id, resume_id=resume.id, status="COMPLETED"
        )
        db_session.add(sess)
        db_session.flush()

        # Pass alias casing variant for core skill; equal score (45) to tier-2 skill
        _add_slot_answer(
            db_session,
            sess.id,
            resume.id,
            1,
            alias.alias.upper(),
            "Concurrency",
            2,
            45.0,
            gaps=["Missed thread lock invariants"],
        )
        _add_slot_answer(
            db_session,
            sess.id,
            resume.id,
            2,
            tier2_skill.canonical_name,
            "Layout",
            2,
            45.0,
            gaps=["Missed flexbox wrapping"],
        )
        _add_slot_answer(
            db_session,
            sess.id,
            resume.id,
            3,
            strong_skill.canonical_name,
            "Indexing",
            3,
            88.0,
        )
        _add_slot_answer(
            db_session,
            sess.id,
            resume.id,
            4,
            other_skill.canonical_name,
            "Routing",
            2,
            72.0,
        )
        db_session.commit()

        res1 = svc.extract_and_upsert_from_session(sess.id)
        assert res1["success"] is True
        assert res1["created"] == 2

        rows = (
            db_session.query(UserWeakness)
            .filter_by(user_id=user.id)
            .order_by(UserWeakness.priority_score.desc())
            .all()
        )
        assert len(rows) == 2
        assert rows[0].skill_id == core_skill.id
        assert rows[0].subtopic_key == "thread_lock_invariants"
        assert rows[1].skill_id == tier2_skill.id
        assert rows[1].subtopic_key == "flexbox_wrapping"
        assert rows[0].priority_score > rows[1].priority_score

        # Re-running must be strictly idempotent
        res2 = svc.extract_and_upsert_from_session(sess.id)
        assert res2["skipped"] is True
        db_session.refresh(rows[0])
        assert rows[0].occurrence_count == 1
    finally:
        _cleanup(db_session, user.id, [s.id for s in skills])


def test_recurrence_and_comparable_difficulty_improvement(db_session: Session):
    user, resume, skills, _ = _seed_user_resume_and_skills(db_session)
    core_skill, _, strong_skill, other_skill = skills
    svc = WeaknessService(db_session)
    try:
        # Session 1: Baseline weak score at L2
        s1 = InterviewSession(id=uuid4(), user_id=user.id, resume_id=resume.id, status="COMPLETED")
        db_session.add(s1)
        db_session.flush()
        _add_slot_answer(db_session, s1.id, resume.id, 1, core_skill.canonical_name, "Transactions", 2, 40.0, gaps=["Gap A"])
        _add_slot_answer(db_session, s1.id, resume.id, 2, strong_skill.canonical_name, "SQL", 2, 80.0)
        _add_slot_answer(db_session, s1.id, resume.id, 3, other_skill.canonical_name, "API", 2, 80.0)
        _add_slot_answer(db_session, s1.id, resume.id, 4, strong_skill.canonical_name, "Joins", 2, 80.0)
        db_session.commit()
        assert svc.extract_and_upsert_from_session(s1.id)["created"] == 1

        # Session 2: Recurrent miss on same gap increments occurrence & keeps row tracked
        s2 = InterviewSession(id=uuid4(), user_id=user.id, resume_id=resume.id, status="COMPLETED")
        db_session.add(s2)
        db_session.flush()
        _add_slot_answer(db_session, s2.id, resume.id, 1, core_skill.canonical_name, "Transactions", 2, 50.0, gaps=["Gap A"])
        _add_slot_answer(db_session, s2.id, resume.id, 2, strong_skill.canonical_name, "SQL", 2, 80.0)
        _add_slot_answer(db_session, s2.id, resume.id, 3, other_skill.canonical_name, "API", 2, 80.0)
        _add_slot_answer(db_session, s2.id, resume.id, 4, strong_skill.canonical_name, "Joins", 2, 80.0)
        db_session.commit()
        assert svc.extract_and_upsert_from_session(s2.id)["updated"] == 1

        wk = db_session.query(UserWeakness).filter_by(user_id=user.id, skill_id=core_skill.id).first()
        assert wk.occurrence_count == 2
        assert wk.identified_gaps == ["Gap A"]
        assert wk.status == "OPEN"

        # Session 3: High score at EASIER difficulty (L1 < baseline L2) must NOT promote to IMPROVED
        s3 = InterviewSession(id=uuid4(), user_id=user.id, resume_id=resume.id, status="COMPLETED")
        db_session.add(s3)
        db_session.flush()
        _add_slot_answer(db_session, s3.id, resume.id, 1, core_skill.canonical_name, "Transactions", 1, 85.0)
        _add_slot_answer(db_session, s3.id, resume.id, 2, strong_skill.canonical_name, "SQL", 2, 80.0)
        _add_slot_answer(db_session, s3.id, resume.id, 3, other_skill.canonical_name, "API", 2, 80.0)
        _add_slot_answer(db_session, s3.id, resume.id, 4, strong_skill.canonical_name, "Joins", 2, 80.0)
        db_session.commit()
        res_s3 = svc.extract_and_upsert_from_session(s3.id)
        assert res_s3["improved"] == 0
        db_session.refresh(wk)
        assert wk.status == "OPEN"

        # Session 4: High score at comparable difficulty (L2 >= baseline L2) promotes to IMPROVED
        s4 = InterviewSession(id=uuid4(), user_id=user.id, resume_id=resume.id, status="COMPLETED")
        db_session.add(s4)
        db_session.flush()
        _add_slot_answer(db_session, s4.id, resume.id, 1, core_skill.canonical_name, "Transactions", 2, 82.0)
        _add_slot_answer(db_session, s4.id, resume.id, 2, strong_skill.canonical_name, "SQL", 2, 80.0)
        _add_slot_answer(db_session, s4.id, resume.id, 3, other_skill.canonical_name, "API", 2, 80.0)
        _add_slot_answer(db_session, s4.id, resume.id, 4, strong_skill.canonical_name, "Joins", 2, 80.0)
        db_session.commit()
        res_s4 = svc.extract_and_upsert_from_session(s4.id)
        assert res_s4["improved"] == 1
        db_session.refresh(wk)
        assert wk.status == "IMPROVED"
    finally:
        _cleanup(db_session, user.id, [s.id for s in skills])


def test_background_evaluation_hook_extracts_weaknesses(db_session: Session):
    from sqlalchemy.orm import sessionmaker

    user, resume, skills, _ = _seed_user_resume_and_skills(db_session)
    core_skill, _, strong_skill, other_skill = skills
    SessionLocal = sessionmaker(bind=db_session.get_bind(), autocommit=False, autoflush=False)
    try:
        sess = InterviewSession(id=uuid4(), user_id=user.id, resume_id=resume.id, status="EVALUATING")
        db_session.add(sess)
        db_session.flush()

        answers = []
        entities = [
            (core_skill.canonical_name, "Caching", 42.0),
            (strong_skill.canonical_name, "Queries", 82.0),
            (other_skill.canonical_name, "Middleware", 78.0),
            (strong_skill.canonical_name, "Schemas", 80.0),
        ]
        for idx, (ent, cat, _) in enumerate(entities, start=1):
            _, ans = _add_slot_answer(
                db_session, sess.id, resume.id, idx, ent, cat, 2, 0.0, status="PENDING"
            )
            answers.append(ans)
        db_session.commit()

        score_by_q = {ans.question_id: sc for ans, (_, _, sc) in zip(answers, entities)}

        def _fake_eval(
            db,
            question_id,
            candidate_answer,
            session_id=None,
            provider_override=None,
            existing_answer=None,
            auto_update_session=False,
        ):
            sc = score_by_q[question_id]
            existing_answer.overall_score = sc
            existing_answer.status = "EVALUATED"
            existing_answer.evaluation_feedback = "Evaluated cleanly"
            existing_answer.identified_gaps = ["Missing eviction policy details"] if sc < 65 else []
            db.commit()
            db.refresh(existing_answer)
            return existing_answer

        with patch("app.services.background_evaluation.answer_evaluator.evaluate_answer", side_effect=_fake_eval):
            result = evaluate_session_batch(
                db_session, sess.id, db_factory=SessionLocal, max_retries=0, base_backoff_s=0.0
            )

        assert result["status"] == "COMPLETED"
        weaknesses = db_session.query(UserWeakness).filter_by(user_id=user.id).all()
        assert len(weaknesses) == 1
        assert weaknesses[0].skill_id == core_skill.id
        assert weaknesses[0].subtopic_key == "eviction_policy_details"
    finally:
        _cleanup(db_session, user.id, [s.id for s in skills])


def test_multiple_gaps_per_question_split_and_allocate_linearly(db_session: Session):
    from app.models.learning import DailyLearningTask
    from app.services.learning.plan_service import PlanService

    user, resume, skills, _ = _seed_user_resume_and_skills(db_session)
    core_skill, _, strong_skill, other_skill = skills
    try:
        sess = InterviewSession(id=uuid4(), user_id=user.id, resume_id=resume.id, status="COMPLETED")
        db_session.add(sess)
        db_session.flush()

        # Q1 has 2 distinct knowledge gaps on core_skill; Q2 has 1 missing_concept on strong_skill below 85
        _add_slot_answer(
            db_session,
            sess.id,
            resume.id,
            1,
            core_skill.canonical_name,
            "Backend",
            2,
            48.0,
            gaps=["Deadlock avoidance", "Thread pool exhaustion"],
        )
        _add_slot_answer(
            db_session,
            sess.id,
            resume.id,
            2,
            strong_skill.canonical_name,
            "Database",
            2,
            78.0,
            gaps=["Composite index selectivity"],
        )
        _add_slot_answer(db_session, sess.id, resume.id, 3, other_skill.canonical_name, "Framework", 2, 90.0)
        _add_slot_answer(db_session, sess.id, resume.id, 4, other_skill.canonical_name, "Framework", 2, 92.0)
        db_session.commit()

        res = WeaknessService(db_session).extract_and_upsert_from_session(sess.id)
        assert res["created"] == 3

        PlanService(db_session).build_or_refresh_plan(user.id, steps_per_weakness=2, max_queue_size=10)
        tasks = (
            db_session.query(DailyLearningTask)
            .filter_by(user_id=user.id)
            .order_by(DailyLearningTask.queue_position.asc())
            .all()
        )
        assert len(tasks) == 6
        assert [t.queue_position for t in tasks] == [1, 2, 3, 4, 5, 6]
        assert {t.subtopic_key for t in tasks} == {
            "deadlock_avoidance",
            "thread_pool_exhaustion",
            "composite_index_selectivity",
        }
    finally:
        _cleanup(db_session, user.id, [s.id for s in skills])
