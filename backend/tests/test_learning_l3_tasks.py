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
from app.services.learning.task_generator import (
    generate_lesson_paragraphs_with_gemini,
    generate_mcqs_with_gemini,
    upgrade_future_task_with_llm,
)
from app.services.learning.task_validator import get_task_prompt_text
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
            for idx, bad_text in enumerate(["idk", "skip", get_task_prompt_text(head_task)], start=1):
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
                        "teaching_paragraph_1": "Brief summary paragraph one covering cache eviction.",
                        "teaching_paragraph_2": "Brief summary paragraph two covering memory bounds.",
                        "mcq_questions": [
                            {
                                "question": " ".join(["extra"] * 38) + "?",
                                "options": ["A", "B", "C", "D"],
                                "correct_index": 0,
                                "explanation": "Expl.",
                            }
                        ] * 3,
                        "expected_key_points": ["eviction"],
                    },
                    provider="mock",
                    model="mock",
                    latency_ms=1.0,
                )
            return LLMGenerationResult(
                raw_content="{}",
                parsed_json={
                    "teaching_paragraph_1": "Eviction removes stale keys when cache memory fills.",
                    "teaching_paragraph_2": "LRU eviction tracks recency to protect bounded memory.",
                    "mcq_questions": [
                        {
                            "question": "How does TTL bounding prevent memory exhaustion under burst writes?",
                            "options": ["Bounds memory", "Slows reads", "Deletes schema", "Stops logs"],
                            "correct_index": 0,
                            "explanation": "Eviction keeps cache memory bounded.",
                        }
                    ] * 3,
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


def test_90s_gemini_lesson_3_tier_mcqs_eval_and_exp_retry(db_session: Session):
    user, other_user, skill, _, tasks = _seed_user_and_task(db_session)
    head_task = tasks[0]
    token = create_access_token({"sub": str(user.id), "email": user.email})
    headers = {"Authorization": f"Bearer {token}"}

    # Seed 50 EXP so user can afford a 40 EXP retry after scoring 1/3
    from app.services.learning.gamification_service import GamificationService
    gam = GamificationService(db_session)
    prof = gam._get_or_create_profile_locked(user.id)
    gam._append_exp_transaction(prof, 50, "TASK_COMPLETION", None, f"seed_{uuid4().hex[:6]}", "Seed 50")
    db_session.commit()

    class _FakeGemini:
        def generate_structured(self, prompt, system_instruction, **kwargs):
            if "teaching_paragraph_1" in prompt:
                return LLMGenerationResult(
                    raw_content="{}",
                    parsed_json={
                        "teaching_paragraph_1": "Eviction policies decide which keys leave a bounded cache when memory is full.",
                        "teaching_paragraph_2": "LRU evicts the least recently accessed entry while protecting hot working-set items.",
                        "expected_key_points": ["bounded cache", "LRU eviction"],
                    },
                    provider="gemini",
                    model="fake-gemini",
                    latency_ms=5.0,
                )
            if "Candidate MCQ Breakdown" in prompt:
                return LLMGenerationResult(
                    raw_content="{}",
                    parsed_json={
                        "feedback": "Good grasp of the Easy core rule; review Medium and Hard eviction trade-offs before advancing.",
                        "missing_points": ["LRU ordering under concurrent reads"],
                    },
                    provider="gemini",
                    model="fake-gemini",
                    latency_ms=5.0,
                )
            return LLMGenerationResult(
                raw_content="{}",
                parsed_json={
                    "mcq_questions": [
                        {
                            "question": "What triggers cache eviction?",
                            "options": ["Reaching configured memory capacity", "Creating a read-only index", "Increasing TTL indefinitely", "Disabling connection pooling"],
                            "correct_index": 0,
                            "difficulty_tier": "easy",
                            "explanation": "Eviction runs when memory capacity is reached.",
                        },
                        {
                            "question": "Which entry does LRU evict first?",
                            "options": ["Least recently accessed key", "Most frequently updated key", "Newest inserted key", "Smallest payload key"],
                            "correct_index": 0,
                            "difficulty_tier": "medium",
                            "explanation": "LRU targets the least recently used entry.",
                        },
                        {
                            "question": "What edge case can hurt pure LRU under scan-heavy workloads?",
                            "options": ["Sequential scans polluting hot keys", "Faster index lookups", "Zero lock contention", "Lower memory fragmentation"],
                            "correct_index": 0,
                            "difficulty_tier": "hard",
                            "explanation": "One-off scans can evict hot keys in pure LRU.",
                        },
                    ]
                },
                provider="gemini",
                model="fake-gemini",
                latency_ms=5.0,
            )

    app.dependency_overrides[get_db] = lambda: db_session
    try:
        fake_llm = _FakeGemini()
        with patch("app.services.llm.factory.get_llm_provider", return_value=fake_llm):
            with TestClient(app) as client:
                r_lesson = client.post(f"/api/v1/learning/tasks/{head_task.id}/start-lesson", headers=headers)
                assert r_lesson.status_code == 200
                assert r_lesson.json()["reading_timer_seconds"] == 90
                assert "bounded cache" in r_lesson.json()["teaching_paragraph_1"]

                r_qs = client.post(f"/api/v1/learning/tasks/{head_task.id}/generate-questions", headers=headers)
                assert r_qs.status_code == 200
                mcqs = r_qs.json()["mcq_questions"]
                assert len(mcqs) == 3
                assert [m["difficulty_tier"] for m in mcqs] == ["easy", "medium", "hard"]
                assert all(len(m["options"]) == 4 for m in mcqs)

                # Answer only Q1 correctly (1/3 -> 8 EXP), Q2/Q3 wrong
                answers_1 = [
                    {"question_index": 0, "selected_option": mcqs[0]["correct_index"]},
                    {"question_index": 1, "selected_option": (mcqs[1]["correct_index"] + 1) % 4},
                    {"question_index": 2, "selected_option": (mcqs[2]["correct_index"] + 1) % 4},
                ]
                r_sub1 = client.post(
                    f"/api/v1/learning/tasks/{head_task.id}/submit",
                    headers=headers,
                    json={"user_response": "", "mcq_answers": answers_1, "idempotency_key": f"m1_{uuid4().hex[:6]}"},
                )
                assert r_sub1.status_code == 200
                b1 = r_sub1.json()
                assert b1["correct_count"] == 1
                assert b1["exp_awarded"] == 8
                assert b1["exp_balance"] == 58
                assert b1["can_retry"] is True
                assert b1["retry_cost_exp"] == 40
                assert "Easy core rule" in b1["feedback"]

                # Retry deducts 40 EXP (58 -> 18) and keeps exact same 3 MCQs
                r_retry = client.post(f"/api/v1/learning/tasks/{head_task.id}/retry", headers=headers)
                assert r_retry.status_code == 200
                rb = r_retry.json()
                assert rb["exp_spent"] == 40
                assert rb["exp_balance"] == 18
                assert rb["task"]["mcq_questions"] == mcqs

                # Answer 3/3 correctly on retry -> earns only incremental delta (35 - 8 = +27 EXP; 18 + 27 = 45)
                answers_2 = [
                    {"question_index": 0, "selected_option": mcqs[0]["correct_index"]},
                    {"question_index": 1, "selected_option": mcqs[1]["correct_index"]},
                    {"question_index": 2, "selected_option": mcqs[2]["correct_index"]},
                ]
                r_sub2 = client.post(
                    f"/api/v1/learning/tasks/{head_task.id}/submit",
                    headers=headers,
                    json={"user_response": "", "mcq_answers": answers_2, "idempotency_key": f"m2_{uuid4().hex[:6]}"},
                )
                assert r_sub2.status_code == 200
                b2 = r_sub2.json()
                assert b2["correct_count"] == 3
                assert b2["stars_earned"] == 3
                assert b2["exp_awarded"] == 27
                assert b2["exp_balance"] == 45
                assert b2["can_retry"] is False
    finally:
        app.dependency_overrides.clear()
        _cleanup_l3(db_session, [user.id, other_user.id], skill.id)
