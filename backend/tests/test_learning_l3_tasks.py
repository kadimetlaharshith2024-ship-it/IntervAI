from unittest.mock import MagicMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import get_db
from app.core.security import create_access_token
from app.main import app
from app.models.learning import DailyLearningTask, LearningTaskAttempt, UserWeakness
from app.models.skill import Skill
from app.models.user import User
from app.services.learning.plan_service import PlanService
from app.services.learning.task_generator import upgrade_future_task_with_llm
from app.services.llm.base import LLMGenerationResult


def _seed_user_and_task(db: Session):
    tag = uuid4().hex[:8]
    user = User(
        id=uuid4(),
        email=f"l3_{tag}@example.com",
        password_hash="hashed",
        full_name=f"L3 User {tag}",
    )
    other_user = User(
        id=uuid4(),
        email=f"l3_other_{tag}@example.com",
        password_hash="hashed",
        full_name=f"L3 Other {tag}",
    )
    skill = Skill(
        canonical_name=f"l3_skill_{tag}",
        display_name=f"SynthCache_{tag}",
        category="Backend",
        tier=1,
    )
    db.add_all([user, other_user, skill])
    db.flush()

    weakness = UserWeakness(
        user_id=user.id,
        skill_id=skill.id,
        subtopic_key="eviction_policy",
        subtopic_display="Eviction Policy",
        baseline_difficulty=2,
        baseline_score=40.0,
        latest_score=40.0,
        severity_score=60.0,
        priority_score=80.0,
        identified_gaps=["Least recently used eviction and memory limits"],
        status="OPEN",
    )
    db.add(weakness)
    db.commit()

    PlanService(db).build_or_refresh_plan(user.id, steps_per_weakness=2, max_queue_size=4)
    tasks = (
        db.query(DailyLearningTask)
        .filter_by(user_id=user.id)
        .order_by(DailyLearningTask.queue_position.asc())
        .all()
    )
    return user, other_user, skill, weakness, tasks


def _cleanup_l3(db: Session, user_ids, skill_id: int):
    for uid in user_ids:
        u = db.query(User).filter(User.id == uid).first()
        if u is not None:
            db.delete(u)
    db.flush()
    db.query(Skill).filter(Skill.id == skill_id).delete(synchronize_session=False)
    db.commit()


def test_today_and_plan_require_auth_and_zero_llm_calls(db_session: Session):
    user, other_user, skill, _, tasks = _seed_user_and_task(db_session)
    token = create_access_token({"sub": str(user.id), "email": user.email})
    headers = {"Authorization": f"Bearer {token}"}

    app.dependency_overrides[get_db] = lambda: db_session
    try:
        with TestClient(app) as client:
            assert client.get("/api/v1/learning/today").status_code in (401, 403)

            with patch("app.services.llm.factory.get_llm_provider") as mock_llm:
                resp_today = client.get("/api/v1/learning/today", headers=headers)
                assert resp_today.status_code == 200
                data_today = resp_today.json()
                assert data_today["has_task"] is True
                assert data_today["task"]["id"] == str(tasks[0].id)
                assert data_today["queue_remaining"] == 2
                assert data_today["open_weaknesses_count"] == 1

                resp_plan = client.get("/api/v1/learning/plan", headers=headers)
                assert resp_plan.status_code == 200
                assert len(resp_plan.json()["pending_tasks"]) == 2
                assert mock_llm.call_count == 0
    finally:
        app.dependency_overrides.clear()
        _cleanup_l3(db_session, [user.id, other_user.id], skill.id)


def test_submit_rejects_refusals_and_prompt_copy(db_session: Session):
    user, other_user, skill, _, tasks = _seed_user_and_task(db_session)
    head_task = tasks[0]
    token = create_access_token({"sub": str(user.id), "email": user.email})
    headers = {"Authorization": f"Bearer {token}"}

    app.dependency_overrides[get_db] = lambda: db_session
    try:
        with TestClient(app) as client:
            for idx, bad_text in enumerate(["idk", "skip", head_task.prompt_text], start=1):
                resp = client.post(
                    f"/api/v1/learning/tasks/{head_task.id}/submit",
                    headers=headers,
                    json={"user_response": bad_text, "idempotency_key": f"bad_{idx}_{uuid4().hex[:6]}"},
                )
                assert resp.status_code == 200
                body = resp.json()
                assert body["passed"] is False
                assert body["task_status"] == "ACTIVE"
                assert body["score"] < 55.0
                assert body["exp_awarded"] == 0
    finally:
        app.dependency_overrides.clear()
        _cleanup_l3(db_session, [user.id, other_user.id], skill.id)


def test_submit_valid_answer_completes_and_enforces_idempotency_and_ownership(db_session: Session):
    user, other_user, skill, weakness, tasks = _seed_user_and_task(db_session)
    head_task = tasks[0]
    token = create_access_token({"sub": str(user.id), "email": user.email})
    other_token = create_access_token({"sub": str(other_user.id), "email": other_user.email})
    headers = {"Authorization": f"Bearer {token}"}
    other_headers = {"Authorization": f"Bearer {other_token}"}

    good_answer = (
        f"In {skill.display_name}, eviction policy removes least recently used entries when "
        f"memory limits are reached, keeping cache usage bounded and predictable."
    )
    idem_key = f"pass_{uuid4().hex[:8]}"

    app.dependency_overrides[get_db] = lambda: db_session
    try:
        with TestClient(app) as client:
            # Cross-user access blocked with 404
            forbidden_resp = client.post(
                f"/api/v1/learning/tasks/{head_task.id}/submit",
                headers=other_headers,
                json={"user_response": good_answer, "idempotency_key": f"other_{uuid4().hex[:6]}"},
            )
            assert forbidden_resp.status_code == 404

            resp1 = client.post(
                f"/api/v1/learning/tasks/{head_task.id}/submit",
                headers=headers,
                json={"user_response": good_answer, "idempotency_key": idem_key},
            )
            assert resp1.status_code == 200
            b1 = resp1.json()
            assert b1["passed"] is True
            assert b1["task_status"] == "COMPLETED"
            assert b1["idempotent_replay"] is False

            # Duplicate idempotency key replays exact attempt without adding rows
            resp2 = client.post(
                f"/api/v1/learning/tasks/{head_task.id}/submit",
                headers=headers,
                json={"user_response": good_answer, "idempotency_key": idem_key},
            )
            assert resp2.status_code == 200
            b2 = resp2.json()
            assert b2["idempotent_replay"] is True
            assert b2["attempt_id"] == b1["attempt_id"]

            # Different idempotency key on an already COMPLETED task returns 400
            resp3 = client.post(
                f"/api/v1/learning/tasks/{head_task.id}/submit",
                headers=headers,
                json={"user_response": good_answer, "idempotency_key": f"new_{uuid4().hex[:6]}"},
            )
            assert resp3.status_code == 400

            db_session.refresh(weakness)
            assert weakness.status == "IN_PROGRESS"
            assert weakness.last_practiced_at is not None
            assert (
                db_session.query(LearningTaskAttempt).filter_by(task_id=head_task.id).count() == 1
            )
    finally:
        app.dependency_overrides.clear()
        _cleanup_l3(db_session, [user.id, other_user.id], skill.id)


def test_cas_upgrade_validates_word_cap_and_rejects_stale_version(db_session: Session):
    user, other_user, skill, _, tasks = _seed_user_and_task(db_session)
    future_task = tasks[1]
    SessionLocal = sessionmaker(bind=db_session.get_bind(), autocommit=False, autoflush=False)

    class _RetryingProvider:
        def __init__(self):
            self.calls = 0

        def generate_structured(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return LLMGenerationResult(
                    raw_content="{}",
                    parsed_json={
                        "concept_brief": "Brief summary.",
                        "prompt_text": " ".join(["extra"] * 38) + "?",
                        "expected_key_points": ["eviction"],
                    },
                    provider="mock",
                    model="mock",
                    latency_ms=1.0,
                )
            return LLMGenerationResult(
                raw_content="{}",
                parsed_json={
                    "concept_brief": "Eviction keeps cache memory bounded.",
                    "prompt_text": f"In {skill.display_name}, why does evicting stale keys protect memory limits?",
                    "expected_key_points": ["eviction", "memory limits"],
                },
                provider="mock",
                model="mock",
                latency_ms=1.0,
            )

    try:
        provider = _RetryingProvider()
        res1 = upgrade_future_task_with_llm(
            task_id=future_task.id,
            expected_version=1,
            db_factory=SessionLocal,
            provider_override=provider,
        )
        assert res1["upgraded"] is True
        assert res1["version"] == 2
        assert provider.calls == 2

        # Re-running with stale expected_version=1 must fail CAS cleanly
        res_stale = upgrade_future_task_with_llm(
            task_id=future_task.id,
            expected_version=1,
            db_factory=SessionLocal,
            provider_override=provider,
        )
        assert res_stale["upgraded"] is False
    finally:
        _cleanup_l3(db_session, [user.id, other_user.id], skill.id)
