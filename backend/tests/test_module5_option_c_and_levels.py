"""Tests for Module 5 / Phase 5: Option C difficulty, level-update cap, skill selection, and anti-repeat."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.core.canonicalizer import normalize_skill_key, resolve_skill_record
from app.core.config import settings
from app.models.interview import InterviewAnswer, InterviewQuestion, InterviewSession
from app.models.project import Project
from app.models.question_bank import QuestionBankQuestion
from app.models.resume import Resume
from app.models.skill import ResumeSkill, Skill, SkillAlias, UserSkillLevel
from app.models.user import User
from app.services.session_service import InterviewSessionService
from app.services.user_skill_level_service import UserSkillLevelService


def _make_user(db: Session, tag: str) -> User:
    user = User(
        id=uuid4(),
        email=f"m5-{tag}-{uuid4().hex[:8]}@example.test",
        password_hash="not-a-real-hash",
        full_name=f"Synthetic User {tag}",
    )
    db.add(user)
    db.flush()
    return user


def _make_resume(db: Session, user: User) -> Resume:
    resume = Resume(
        id=uuid4(),
        user_id=user.id,
        filename="synthetic_resume.pdf",
        raw_text="synthetic resume text",
    )
    db.add(resume)
    db.flush()
    return resume


def _make_skill(db: Session, name: str, category: str = "Language", display: str | None = None) -> Skill:
    key = normalize_skill_key(name)
    existing = db.query(Skill).filter(Skill.canonical_name == key).first()
    if existing is not None:
        return existing
    skill = Skill(canonical_name=key, display_name=display or name, category=category)
    db.add(skill)
    db.flush()
    return skill


def _add_bank_question(
    db: Session,
    skill: Skill,
    level: int,
    idx: int,
    topic: str = "Core",
) -> QuestionBankQuestion:
    q = QuestionBankQuestion(
        id=uuid4(),
        question_id=f"SYN_{skill.canonical_name.upper()[:10]}_{level}_{idx}_{uuid4().hex[:6]}",
        skill=skill.canonical_name,
        skill_id=skill.id,
        topic=f"{topic}-{level}-{idx}",
        difficulty_level=level,
        question_type="scenario",
        question=f"In a synthetic {skill.display_name} service, how would you handle case {level}-{idx}?",
        expected_concepts=["design", "trade-offs"],
        key_points=["Explain the trade-off clearly", "Describe a concrete safeguard"],
        is_active=True,
        source="synthetic_test",
    )
    db.add(q)
    db.flush()
    return q


def _make_evaluated_session(
    db: Session,
    user: User,
    resume: Resume,
    slots: list[tuple[int, str, str, float]],
    overall_score: float,
) -> InterviewSession:
    session = InterviewSession(
        id=uuid4(),
        user_id=user.id,
        resume_id=resume.id,
        status="COMPLETED",
        current_difficulty=2,
        overall_score=overall_score,
        completed_questions=len(slots),
        total_questions=6,
        session_state={"end_reason": "USER_COMPLETED"},
        started_at=datetime.now(timezone.utc),
        completed_at=datetime.now(timezone.utc),
    )
    db.add(session)
    db.flush()

    for pos, slot_type, entity, score in slots:
        q = InterviewQuestion(
            id=uuid4(),
            session_id=session.id,
            resume_id=resume.id,
            question_text=f"Synthetic question {pos}?",
            difficulty=2,
            category="Core",
            question_type="skills" if slot_type == "skill" else "project",
            slot_type="skills" if slot_type == "skill" else "project",
            slot_position=pos,
            slot_status="ANSWERED",
            target_entity=entity,
        )
        db.add(q)
        db.flush()
        ans = InterviewAnswer(
            id=uuid4(),
            question_id=q.id,
            session_id=session.id,
            candidate_answer="Synthetic answer",
            status="EVALUATED",
            overall_score=score,
            evaluation_confidence=0.9,
        )
        db.add(ans)
    db.flush()
    return session


def test_first_update_respects_one_step_cap_from_default(db_session: Session) -> None:
    """Initializing EWMA from the first extreme score must still move at most +/-1 from default level 2."""
    user_hi = _make_user(db_session, "cap-hi")
    resume_hi = _make_resume(db_session, user_hi)
    skill_a = _make_skill(db_session, "synth_alpha", display="SynthAlpha")

    s_hi = _make_evaluated_session(
        db_session,
        user_hi,
        resume_hi,
        slots=[
            (1, "skill", skill_a.canonical_name, 100.0),
            (2, "skill", skill_a.canonical_name, 100.0),
            (3, "skill", skill_a.canonical_name, 100.0),
            (4, "project", skill_a.canonical_name, 100.0),
        ],
        overall_score=100.0,
    )
    svc = UserSkillLevelService(db_session)
    res_hi = svc.update_levels_from_session(s_hi.id)
    assert res_hi["success"] is True
    assert res_hi["skills"][0]["old_level"] == settings.DEFAULT_USER_LEVEL
    assert res_hi["skills"][0]["new_level"] == settings.DEFAULT_USER_LEVEL + 1
    assert res_hi["overall_level"]["old"] == settings.DEFAULT_USER_LEVEL
    assert res_hi["overall_level"]["new"] == settings.DEFAULT_USER_LEVEL + 1

    user_lo = _make_user(db_session, "cap-lo")
    resume_lo = _make_resume(db_session, user_lo)
    s_lo = _make_evaluated_session(
        db_session,
        user_lo,
        resume_lo,
        slots=[
            (1, "skill", skill_a.canonical_name, 0.0),
            (2, "skill", skill_a.canonical_name, 0.0),
            (3, "skill", skill_a.canonical_name, 0.0),
            (4, "project", skill_a.canonical_name, 0.0),
        ],
        overall_score=0.0,
    )
    res_lo = svc.update_levels_from_session(s_lo.id)
    assert res_lo["success"] is True
    assert res_lo["skills"][0]["old_level"] == settings.DEFAULT_USER_LEVEL
    assert res_lo["skills"][0]["new_level"] == settings.DEFAULT_USER_LEVEL - 1
    assert res_lo["overall_level"]["new"] == settings.DEFAULT_USER_LEVEL - 1


def test_project_slots_do_not_update_per_skill_levels(db_session: Session) -> None:
    """Q4-Q6 project slots must never create or increment per-skill levels."""
    user = _make_user(db_session, "proj-skip")
    resume = _make_resume(db_session, user)
    skill_q = _make_skill(db_session, "synth_core", display="SynthCore")
    proj_tool_1 = _make_skill(db_session, "synth_bundler", display="SynthBundler")
    proj_tool_2 = _make_skill(db_session, "synth_host", display="SynthHost")

    session = _make_evaluated_session(
        db_session,
        user,
        resume,
        slots=[
            (1, "skill", skill_q.canonical_name, 90.0),
            (2, "skill", skill_q.canonical_name, 90.0),
            (3, "skill", skill_q.canonical_name, 90.0),
            (4, "project", proj_tool_1.canonical_name, 95.0),
            (5, "project", proj_tool_2.canonical_name, 95.0),
            (6, "project", proj_tool_2.canonical_name, 95.0),
        ],
        overall_score=92.5,
    )

    result = UserSkillLevelService(db_session).update_levels_from_session(session.id)
    assert result["success"] is True
    updated_ids = {item["skill_id"] for item in result["skills"]}
    assert updated_ids == {skill_q.id}
    assert proj_tool_1.id not in updated_ids
    assert proj_tool_2.id not in updated_ids

    assert db_session.query(UserSkillLevel).filter_by(user_id=user.id, skill_id=proj_tool_1.id).first() is None
    assert db_session.query(UserSkillLevel).filter_by(user_id=user.id, skill_id=proj_tool_2.id).first() is None
    # Overall level still reflects whole session score (capped at +1)
    assert result["overall_level"]["new"] == settings.DEFAULT_USER_LEVEL + 1


def test_skill_level_update_resolves_alias_variants(db_session: Session) -> None:
    """D7: alias/spacing variants like '<name> sql' resolve to canonical '<name>sql'."""
    token = uuid4().hex[:6]
    user = _make_user(db_session, "alias")
    resume = _make_resume(db_session, user)
    canonical = _make_skill(db_session, f"synth{token}sql", display=f"Synth{token}SQL")
    spaced_alias = f"synth{token} sql"
    dashed_alias = f"SYNTH{token}-SQL"
    db_session.add(SkillAlias(alias=spaced_alias, skill_id=canonical.id))
    db_session.flush()

    assert resolve_skill_record(db_session, spaced_alias.title()).id == canonical.id

    session = _make_evaluated_session(
        db_session,
        user,
        resume,
        slots=[
            (1, "skill", spaced_alias, 90.0),
            (2, "skill", dashed_alias, 90.0),
            (3, "skill", canonical.canonical_name, 90.0),
            (4, "project", "other", 90.0),
        ],
        overall_score=90.0,
    )
    res = UserSkillLevelService(db_session).update_levels_from_session(session.id)
    assert res["success"] is True
    assert len(res["skills"]) == 1
    assert res["skills"][0]["skill_id"] == canonical.id
    assert res["skills"][0]["new_level"] == settings.DEFAULT_USER_LEVEL + 1


def test_skill_selection_orders_by_prominence_then_recency_then_key(db_session: Session) -> None:
    """Candidate skills order by resume prominence, then least recently tested, then lowercase key."""
    user = _make_user(db_session, "order")
    resume = _make_resume(db_session, user)

    s_a = _make_skill(db_session, "synth_beta", category="Language")
    s_b = _make_skill(db_session, "synth_alpha", category="Language")
    s_c = _make_skill(db_session, "synth_gamma", category="Language")

    for s in (s_a, s_b, s_c):
        db_session.add(ResumeSkill(resume_id=resume.id, skill_id=s.id, extraction_confidence=0.9))
        _add_bank_question(db_session, s, level=2, idx=1)

    proj = Project(
        id=uuid4(),
        resume_id=resume.id,
        project_identifier="proj_1",
        name="Synthetic Service",
        technologies=[s_c.canonical_name],
        evidence_texts=[f"Built core pipeline in {s_c.canonical_name}."],
    )
    db_session.add(proj)

    # Mark s_b as recently tested so s_a (tie prominence, never tested) beats s_b
    past = InterviewSession(
        id=uuid4(),
        user_id=user.id,
        resume_id=resume.id,
        status="COMPLETED",
        current_difficulty=2,
        started_at=datetime.now(timezone.utc) - timedelta(days=1),
    )
    db_session.add(past)
    db_session.flush()
    db_session.add(InterviewQuestion(
        id=uuid4(),
        session_id=past.id,
        resume_id=resume.id,
        question_text="Old q?",
        difficulty=2,
        category="Core",
        question_type="skills",
        slot_type="skills",
        slot_position=1,
        slot_status="ANSWERED",
        target_entity=s_b.canonical_name,
    ))
    db_session.flush()

    svc = InterviewSessionService()
    ordered = svc._order_candidate_skills(db_session, resume.id, [proj], user.id, max_level=4)
    assert ordered == [s_c.canonical_name, s_a.canonical_name, s_b.canonical_name]


def test_option_c_tight_band_and_max_level_guard(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    """Q1-Q3 requested levels stay inside [base-1, base+1] (span <= 2) and never exceed MAX_QUESTION_LEVEL."""
    monkeypatch.setattr(settings, "MAX_QUESTION_LEVEL", 4)
    user = _make_user(db_session, "band")
    resume = _make_resume(db_session, user)

    s1 = _make_skill(db_session, "synth_band_one", category="Language")
    s2 = _make_skill(db_session, "synth_band_two", category="Language")
    s3 = _make_skill(db_session, "synth_band_three", category="Language")

    for s in (s1, s2, s3):
        db_session.add(ResumeSkill(resume_id=resume.id, skill_id=s.id, extraction_confidence=0.9))
        for lvl in (1, 2, 3, 4, 5):
            _add_bank_question(db_session, s, level=lvl, idx=1)

    # Set skewed per-skill levels (2, 4, 5) -> median capped to [1,4] is 4, band=[3,4]
    db_session.add_all([
        UserSkillLevel(user_id=user.id, skill_id=s1.id, level=2, overall_level=5, interviews_count=1),
        UserSkillLevel(user_id=user.id, skill_id=s2.id, level=4, interviews_count=1),
        UserSkillLevel(user_id=user.id, skill_id=s3.id, level=5, interviews_count=1),
    ])
    db_session.flush()

    svc = InterviewSessionService()
    plan = svc._generate_question_plan(
        resume_id=resume.id,
        db=db_session,
        initial_difficulty=5,
        user_id=user.id,
        skill_levels={s1.canonical_name: 2, s2.canonical_name: 4, s3.canonical_name: 5},
    )
    skill_items = [p for p in plan if p.question_type == "skills"]
    proj_items = [p for p in plan if p.question_type == "project"]

    skill_diffs = [p.difficulty for p in skill_items]
    assert len(skill_diffs) == 3
    assert max(skill_diffs) - min(skill_diffs) <= 2
    assert all(1 <= d <= settings.MAX_QUESTION_LEVEL for d in skill_diffs)
    assert all(1 <= p.difficulty <= settings.MAX_QUESTION_LEVEL for p in proj_items)


def test_fallback_prefers_other_candidate_skill_inside_band(db_session: Session, caplog) -> None:
    """When a skill lacks questions inside the band, pick another candidate skill inside the band and log it."""
    user = _make_user(db_session, "fallback")
    s_missing = _make_skill(db_session, "synth_only_l1", category="Language")
    s_in_band = _make_skill(db_session, "synth_has_l3", category="Language")
    _add_bank_question(db_session, s_missing, level=1, idx=1)
    q_in_band = _add_bank_question(db_session, s_in_band, level=3, idx=1)

    svc = InterviewSessionService()
    with caplog.at_level("WARNING"):
        picked = svc._select_question_for_skill_slot(
            db=db_session,
            target_skill=s_missing.canonical_name,
            target_difficulty=3,
            selected_questions=[],
            candidate_id=user.id,
            candidate_skills=[s_missing.canonical_name, s_in_band.canonical_name],
            band_low=2,
            band_high=4,
            max_level=4,
        )

    assert picked is not None
    assert picked.id == q_in_band.id
    assert picked.difficulty_level == 3
    assert any("other_candidate_skill_in_band" in rec.message for rec in caplog.records)


def test_three_consecutive_sessions_no_repeats_and_in_band(db_session: Session) -> None:
    """Three consecutive sessions serve distinct questions, keep levels in band, and never exceed MAX_QUESTION_LEVEL."""
    user = _make_user(db_session, "three-sess")
    resume = _make_resume(db_session, user)
    skills = [
        _make_skill(db_session, "synth_s1", category="Language"),
        _make_skill(db_session, "synth_s2", category="Language"),
        _make_skill(db_session, "synth_s3", category="Language"),
    ]
    for s in skills:
        db_session.add(ResumeSkill(resume_id=resume.id, skill_id=s.id, extraction_confidence=0.9))
        for lvl in (1, 2, 3, 4):
            for idx in range(1, 5):
                _add_bank_question(db_session, s, level=lvl, idx=idx)

    db_session.add(Project(
        id=uuid4(),
        resume_id=resume.id,
        project_identifier="proj_1",
        name="Synthetic Platform",
        technologies=[skills[0].canonical_name, skills[1].canonical_name],
        evidence_texts=["Built synthetic service."],
    ))
    db_session.flush()

    svc = InterviewSessionService()
    seen_qids: set = set()
    session_summaries = []

    for run_idx in range(3):
        plan = svc._generate_question_plan(
            resume_id=resume.id,
            db=db_session,
            initial_difficulty=2,
            user_id=user.id,
            skill_levels={s.canonical_name: 2 for s in skills},
        )
        sess = InterviewSession(
            id=uuid4(),
            user_id=user.id,
            resume_id=resume.id,
            status="COMPLETED",
            current_difficulty=2,
            started_at=datetime.now(timezone.utc) + timedelta(minutes=run_idx),
        )
        db_session.add(sess)
        db_session.flush()
        svc._create_questions_from_plan(sess, plan, db_session)
        db_session.flush()

        skill_items = [p for p in plan if p.question_type == "skills"]
        diffs = [p.difficulty for p in skill_items]
        qids = [p.source_question_id for p in skill_items]

        assert len(qids) == 3
        assert len(set(qids)) == 3
        assert seen_qids.isdisjoint(qids), f"Repeated questions in session {run_idx + 1}"
        assert max(diffs) - min(diffs) <= 2
        assert all(1 <= d <= settings.MAX_QUESTION_LEVEL for d in diffs)

        seen_qids.update(qids)
        session_summaries.append((run_idx + 1, diffs, [str(q) for q in qids]))

    assert len(seen_qids) == 9
    assert len(session_summaries) == 3
