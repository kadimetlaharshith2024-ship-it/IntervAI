"""Synthetic tests for Tier-1/Tier-2 skill circular rotation, project family LRU rotation, and plain-English validator."""
import random
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.canonicalizer import resolve_skill_tier
from app.core.config import settings
from app.models.interview import Base, InterviewAnswer, InterviewQuestion, InterviewSession
from app.models.question_bank import QuestionBankQuestion
from app.models.project import Project
from app.models.resume import Resume
from app.models.skill import ResumeSkill, Skill, UserSkillLevel
from app.models.user import User
from app.services.llm.base import LLMGenerationResult
from app.services.session_service import (
    PROJECT_FAMILY_DEFINITIONS,
    TYPE_TO_FAMILY,
    session_service,
    upgrade_project_slot_with_llm,
    validate_project_question,
)


@pytest.fixture(scope="function")
def sqlite_db():
    """Isolated SQLite session for synthetic rotation tests."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        echo=False,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionLocal()
    try:
        yield db, SessionLocal
    finally:
        db.close()
        Base.metadata.drop_all(engine)


def _seed_synthetic_bank(db, skill_defs, level_fn=None):
    """Populate Skill + active QuestionBankQuestion rows without any real LLM calls."""
    created_skills = []
    for idx, (canon, category, tier) in enumerate(skill_defs, start=100):
        sk = Skill(id=idx, canonical_name=canon, display_name=canon.title(), category=category, tier=tier)
        db.add(sk)
        created_skills.append(sk)
    db.flush()

    for sk in created_skills:
        levels = level_fn(sk) if level_fn else [1, 2, 3, 4]
        for lvl in levels:
            for copy_idx in range(2):
                db.add(
                    QuestionBankQuestion(
                        id=uuid4(),
                        question_id=f"SYN_{sk.id}_L{lvl}_{copy_idx}_{uuid4().hex[:6]}",
                        skill=sk.canonical_name,
                        skill_id=sk.id,
                        topic="Core",
                        difficulty_level=lvl,
                        question_type="concept",
                        question=f"In {sk.display_name}, how does level {lvl} behavior work for case {copy_idx}?",
                        expected_concepts=["design"],
                        key_points=["Explain concept", "Give example"],
                        is_active=True,
                        source="synthetic_test",
                    )
                )
    db.flush()
    return created_skills


def test_tier2_skipped_while_tier1_has_in_band_questions_and_circular_rotates(sqlite_db):
    """Tier-1 skills rotate circularly by unseen/oldest history; Tier-2 skills stay out while >=3 Tier-1 qualify."""
    db, _ = sqlite_db
    rng = random.Random(42)
    tag = uuid4().hex[:6]

    tier1_defs = [(f"syn_core_{i}_{tag}", rng.choice(["Framework", "Database", "Language"]), 1) for i in range(6)]
    tier2_defs = [
        (f"syn_host_{tag}", "Hosting", 2),
        (f"syn_ide_{tag}", "IDE/Editor", 2),
        (f"syn_markup_{tag}", "Markup/Styling", 2),
        (f"syn_vcs_{tag}", "VCS Tooling", 2),
    ]
    all_skills = _seed_synthetic_bank(db, tier1_defs + tier2_defs)

    user = User(id=uuid4(), email=f"u_{tag}@example.com", password_hash="x", full_name="Synthetic User 1")
    resume = Resume(id=uuid4(), user_id=user.id, filename="syn.pdf", raw_text="synthetic")
    db.add_all([user, resume])
    db.flush()

    for sk in all_skills:
        db.add(ResumeSkill(resume_id=resume.id, skill_id=sk.id, extraction_confidence=0.95))
    # Give a Tier-2 skill high project prominence to prove tier still wins over prominence
    proj = Project(
        id=uuid4(),
        resume_id=resume.id,
        project_identifier=f"proj_a_{tag}",
        name=f"SynthAlpha {tag}",
        technologies=[tier2_defs[0][0], tier1_defs[0][0]],
        evidence_texts=[f"Built SynthAlpha {tag} deploying {tier2_defs[0][0]}."],
    )
    db.add(proj)
    db.commit()

    tier1_names = {s[0] for s in tier1_defs}
    seen_s1_s2 = []
    for sess_idx in range(4):
        sess = session_service.create_session(
            resume_id=resume.id,
            db=db,
            initial_difficulty=2,
            user_id=user.id,
        )
        qs = (
            db.query(InterviewQuestion)
            .filter(InterviewQuestion.session_id == sess.id, InterviewQuestion.slot_position <= 3)
            .order_by(InterviewQuestion.slot_position.asc())
            .all()
        )
        picked = [q.target_entity for q in qs]
        assert len(set(picked)) == 3
        assert all(p in tier1_names for p in picked), f"Tier-2 leaked into session {sess_idx}: {picked}"
        assert all(1 <= q.difficulty <= settings.MAX_QUESTION_LEVEL for q in qs)
        seen_s1_s2.append(picked)

    # First two sessions together cover all 6 unique Tier-1 skills cleanly
    assert len(set(seen_s1_s2[0]) | set(seen_s1_s2[1])) == 6


def test_tier2_used_as_fallback_only_when_fewer_than_3_tier1_in_band(sqlite_db):
    """When only 1 Tier-1 skill has in-band questions, Tier-2 fills the remaining slots."""
    db, _ = sqlite_db
    tag = uuid4().hex[:6]
    defs = [
        (f"syn_core_only_{tag}", "Backend", 1),
        (f"syn_core_l1_only_{tag}", "Language", 1),  # L1 only, excluded from L3-L4 band
        (f"syn_host_a_{tag}", "Hosting", 2),
        (f"syn_vcs_b_{tag}", "VCS Tooling", 2),
    ]

    def level_fn(sk):
        if sk.canonical_name == defs[1][0]:
            return [1]
        return [2, 3, 4]

    skills = _seed_synthetic_bank(db, defs, level_fn=level_fn)
    user = User(id=uuid4(), email=f"u2_{tag}@example.com", password_hash="x", full_name="Synthetic User 2")
    resume = Resume(id=uuid4(), user_id=user.id, filename="s2.pdf", raw_text="synthetic")
    db.add_all([user, resume])
    db.flush()
    for sk in skills:
        db.add(ResumeSkill(resume_id=resume.id, skill_id=sk.id, extraction_confidence=0.9))
        db.add(UserSkillLevel(user_id=user.id, skill_id=sk.id, level=3))
    db.add(Project(id=uuid4(), resume_id=resume.id, project_identifier=f"p_{tag}", name=f"Proj {tag}", technologies=[defs[0][0]], evidence_texts=["API service."]))
    db.commit()

    sess = session_service.create_session(
        resume_id=resume.id,
        db=db,
        initial_difficulty=3,
        user_id=user.id,
    )
    qs = (
        db.query(InterviewQuestion)
        .filter(InterviewQuestion.session_id == sess.id, InterviewQuestion.slot_position <= 3)
        .order_by(InterviewQuestion.slot_position.asc())
        .all()
    )
    picked = [q.target_entity for q in qs]
    assert len(set(picked)) == 3
    assert defs[0][0] in picked
    assert defs[2][0] in picked and defs[3][0] in picked


def test_project_rotation_families_categories_and_focus_tech_synthetic(sqlite_db):
    """All >=3 projects rotate LRU; families stay distinct per session; category gates & focus tech work."""
    db, _ = sqlite_db
    tag = uuid4().hex[:6]
    skill_defs = [
        (f"syn_fw_{tag}", "Framework", 1),
        (f"syn_db_{tag}", "Database", 1),
        (f"syn_ai_{tag}", "AI/ML", 1),
        (f"syn_host_{tag}", "Hosting", 2),
        (f"syn_ide_{tag}", "IDE/Editor", 2),
    ]
    skills = _seed_synthetic_bank(db, skill_defs)

    user = User(id=uuid4(), email=f"u3_{tag}@example.com", password_hash="x", full_name="Synthetic User 3")
    resume = Resume(id=uuid4(), user_id=user.id, filename="s3.pdf", raw_text="synthetic")
    db.add_all([user, resume])
    db.flush()
    for sk in skills:
        db.add(ResumeSkill(resume_id=resume.id, skill_id=sk.id, extraction_confidence=0.9))

    # 4 projects: 4th is static UI-only (no DB, no AI) to verify category gating!
    p1 = Project(id=uuid4(), resume_id=resume.id, project_identifier="p1", name=f"ProjOne_{tag}", technologies=[f"syn_host_{tag}", f"syn_fw_{tag}", f"syn_db_{tag}"], evidence_texts=["Built REST workflow."])
    p2 = Project(id=uuid4(), resume_id=resume.id, project_identifier="p2", name=f"ProjTwo_{tag}", technologies=[f"syn_ide_{tag}", f"syn_ai_{tag}", f"syn_fw_{tag}"], evidence_texts=["Built AI inference."])
    p3 = Project(id=uuid4(), resume_id=resume.id, project_identifier="p3", name=f"ProjThree_{tag}", technologies=[f"syn_fw_{tag}", f"syn_db_{tag}"], evidence_texts=["Stored records."])
    p4 = Project(id=uuid4(), resume_id=resume.id, project_identifier="p4", name=f"ProjFour_{tag}", technologies=[f"syn_ide_{tag}"], evidence_texts=["Clean static layout."])
    db.add_all([p1, p2, p3, p4])
    db.commit()

    seen_projects = set()
    for sess_num in range(4):
        sess = session_service.create_session(resume_id=resume.id, db=db, initial_difficulty=3, user_id=user.id)
        p_slots = (
            db.query(InterviewQuestion)
            .filter(InterviewQuestion.session_id == sess.id, InterviewQuestion.slot_position >= 4)
            .order_by(InterviewQuestion.slot_position.asc())
            .all()
        )
        assert len(p_slots) == 3
        assert len({q.target_project for q in p_slots}) == 3
        assert len({q.question_family for q in p_slots}) == 3
        for q in p_slots:
            seen_projects.add(q.target_project)
            assert q.question_family in PROJECT_FAMILY_DEFINITIONS
            assert TYPE_TO_FAMILY[q.project_question_type] == q.question_family
            assert len(q.question_text.split()) <= settings.MAX_PROJECT_QUESTION_WORDS
            if q.target_project == p4.name:
                assert q.question_family not in ("database_storage", "ai_ml_specific")
            if q.question_family != "testing_deployment" and q.target_project in (p1.name, p2.name, p3.name):
                # Focus tech must come from core stack rather than Hosting/IDE tier-2 categories
                assert q.target_entity not in (f"syn_host_{tag}", f"syn_ide_{tag}")

    # Rotating all 4 projects means ProjFour appears by session 2 (within 4 sessions all 4 appear)
    assert len(seen_projects) == 4


def test_validator_enforces_35_word_limit_and_llm_retries_on_similarity(sqlite_db, monkeypatch):
    """LLM validator rejects >35 words and duplicate similarity (retried up to 2 times)."""
    db, SessionLocal = sqlite_db
    monkeypatch.setattr(settings, "LLM_PROVIDER", "mock")

    tag = uuid4().hex[:6]
    user = User(id=uuid4(), email=f"u4_{tag}@example.com", password_hash="x", full_name="Synthetic User 4")
    resume = Resume(id=uuid4(), user_id=user.id, filename="s4.pdf", raw_text="synthetic")
    db.add_all([user, resume])
    db.flush()

    proj = Project(
        id=uuid4(),
        resume_id=resume.id,
        project_identifier="p_val",
        name=f"SignalApp_{tag}",
        technologies=["Python"],
        evidence_texts=["Processes events cleanly."],
    )
    db.add(proj)
    prev_sess = InterviewSession(id=uuid4(), user_id=user.id, resume_id=resume.id, status="COMPLETED")
    cur_sess = InterviewSession(id=uuid4(), user_id=user.id, resume_id=resume.id, status="IN_PROGRESS")
    db.add_all([prev_sess, cur_sess])
    db.flush()

    past_q = InterviewQuestion(
        id=uuid4(),
        session_id=prev_sess.id,
        resume_id=resume.id,
        question_text=f"In SignalApp_{tag}, how would you handle background worker timeouts when load spikes?",
        question_type="project",
        project_question_type="fault_tolerance",
        question_family="reliability_debugging",
        target_project=proj.name,
        slot_position=4,
        slot_type="project",
        source="llm",
    )
    cur_slot = InterviewQuestion(
        id=uuid4(),
        session_id=cur_sess.id,
        resume_id=resume.id,
        question_text=f"In SignalApp_{tag}, if requests suddenly fail or hang, how would you find the bug?",
        question_type="project",
        project_question_type="debugging",
        question_family="reliability_debugging",
        target_project=proj.name,
        slot_position=4,
        slot_type="project",
        source="baseline",
        version=1,
    )
    db.add_all([past_q, cur_slot])
    db.commit()

    # Structural check rejects >35 words
    long_text = f"In SignalApp_{tag}, " + " ".join(["word"] * 35) + "?"
    ok, reason = validate_project_question(long_text, proj.name)
    assert ok is False and "Too long" in reason

    class _RetryingMockProvider:
        def __init__(self):
            self.calls = 0

        def generate_structured(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return LLMGenerationResult(
                    raw_content="{}",
                    parsed_json={
                        "question_text": f"In SignalApp_{tag}, " + " ".join(["detail"] * 36) + "?",
                        "expected_concepts": ["retry"],
                    },
                    provider="mock",
                    model="mock",
                    latency_ms=1.0,
                )
            if self.calls == 2:
                return LLMGenerationResult(
                    raw_content="{}",
                    parsed_json={
                        "question_text": f"In SignalApp_{tag}, how would you handle background worker timeouts when load spikes?",
                        "expected_concepts": ["timeouts"],
                    },
                    provider="mock",
                    model="mock",
                    latency_ms=1.0,
                )
            return LLMGenerationResult(
                raw_content="{}",
                parsed_json={
                    "question_text": f"In SignalApp_{tag}, how would you trace a slow API call using simple request logs?",
                    "expected_concepts": ["logging", "tracing"],
                },
                provider="mock",
                model="mock",
                latency_ms=1.0,
            )

    provider = _RetryingMockProvider()
    res = upgrade_project_slot_with_llm(
        session_id=cur_sess.id,
        question_id=cur_slot.id,
        expected_version=1,
        db_factory=SessionLocal,
        provider_override=provider,
    )
    assert provider.calls == 3
    assert res["upgraded"] is True
    assert len(res["question_text"].split()) <= 35

    db.expire_all()
    refreshed = db.query(InterviewQuestion).filter(InterviewQuestion.id == cur_slot.id).first()
    assert refreshed.source == "llm"
    assert refreshed.version == 2
