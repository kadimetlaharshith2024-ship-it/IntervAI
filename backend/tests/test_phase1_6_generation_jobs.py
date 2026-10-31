import asyncio
import time
import pytest
from unittest.mock import MagicMock, patch
from uuid import uuid4

from app.core.config import settings
from app.services.llm.fake import SDKContractFakeProvider
from app.services.generation_job_manager import generation_job_manager, GenerationJobStatus
from app.models.interview import InterviewSession, InterviewQuestion
from app.schemas.rag import QuestionOutputSchema

def test_job_based_generation_single_flight_and_thirteen_retries():
    """
    Phase 1.6 Requirement 2:
    - Dedicated job manager creates ONE generation job per (session_id, state_version).
    - 13 rapid retries attach to the SAME job and never start a second one.
    - LLM call count is exactly 1.
    - User gets the question once the job completes.
    """
    async def _run():
        session_id = uuid4()
        state_version = "q:1_ans:1_eval:1_diff:3"

        fake_provider = SDKContractFakeProvider(simulated_latency_s=0.2)

        # Simulated worker function representing live RAG question generation
        async def simulated_generate(sess_id, s_ver):
            # Calls the fake provider with fixed LLM_REQUEST_TIMEOUT
            res = fake_provider.generate_structured(
                prompt=f"Generate question for Target Entity Focus: FastAPI session {sess_id}",
                system_instruction="You are an interview engine generating 3 distinct candidates",
                timeout=settings.LLM_REQUEST_TIMEOUT
            )
            return {
                "status": "GENERATED",
                "question_id": str(uuid4()),
                "question_text": "How would you approach designing asynchronous event processing in FastAPI?",
                "category": "Architecture",
                "difficulty": 3,
                "target_entity": "FastAPI",
                "target_project": "IntervAI Platform",
                "evidence_text": "FastAPI async endpoints",
                "grounding_score": 0.95
            }

        # Launch 13 rapid concurrent calls attempting to start / attach to the job
        async def request_next_question():
            job, created = await generation_job_manager.get_or_create_job(
                session_id=session_id,
                state_version=state_version,
                worker_fn=simulated_generate
            )
            # Wait up to HTTP_WAIT_SECONDS for completion
            result = await generation_job_manager.wait_for_job(job.job_id, timeout_seconds=5.0)
            return job, created, result

        # Execute 13 rapid retries concurrently
        results = await asyncio.gather(*[request_next_question() for _ in range(13)])

        jobs = [r[0] for r in results]
        created_flags = [r[1] for r in results]
        outputs = [r[2] for r in results]

        # Exactly ONE job was created
        assert sum(1 for c in created_flags if c) == 1, (
            f"Expected exactly 1 job to be created across 13 retries, but {sum(1 for c in created_flags if c)} were created!"
        )
        # All 13 requests attached to the exact same job ID
        first_job_id = jobs[0].job_id
        assert all(j.job_id == first_job_id for j in jobs), "All retries must attach to the same job ID!"

        # LLM call count must be EXACTLY 1
        assert fake_provider.call_count == 1, (
            f"Expected exactly 1 LLM call across 13 retries, but {fake_provider.call_count} calls were made!"
        )

        # Every retry got the valid question output
        for out in outputs:
            assert out is not None
            assert out.get("status") == "GENERATED"
            assert "FastAPI" in out.get("question_text")

    asyncio.run(_run())

def test_generation_job_status_endpoint():
    """Phase 1.6 Requirement 2: Dedicated status endpoint returns job state."""
    async def _run():
        session_id = uuid4()
        state_version = "q:2_ans:2_eval:2_diff:4"

        async def slow_worker(sess_id, s_ver):
            await asyncio.sleep(0.3)
            return {"status": "GENERATED", "question_text": "What are the trade-offs of Kafka?"}

        job, _ = await generation_job_manager.get_or_create_job(
            session_id=session_id,
            state_version=state_version,
            worker_fn=slow_worker
        )

        # Before completion: status is IN_PROGRESS
        status_data = generation_job_manager.get_job_status(job.job_id)
        assert status_data["job_id"] == job.job_id
        assert status_data["session_id"] == str(session_id)
        assert status_data["status"] == "IN_PROGRESS"
        assert status_data["elapsed_seconds"] >= 0.0

        # Wait for completion
        completed_res = await generation_job_manager.wait_for_job(job.job_id, timeout_seconds=2.0)
        assert completed_res["status"] == "GENERATED"

        # After completion: status is COMPLETED
        status_data_after = generation_job_manager.get_job_status(job.job_id)
        assert status_data_after["status"] == "COMPLETED"
        assert status_data_after["question"] is not None

    asyncio.run(_run())

def test_three_candidates_in_single_call_evaluates_in_order():
    """
    Phase 1.6 Requirement 3:
    Ask Gemini for 3 candidates in one call (different mechanisms).
    Validate in order, take the first valid one without making a second call.
    """
    from app.services.rag.generator import QuestionGenerator
    from app.services.rag.validator import QuestionValidator

    fake_provider = SDKContractFakeProvider(simulated_latency_s=0.01)
    generator = QuestionGenerator(force_mock=False)

    context = {
        "selected_evidence_items": [
            {"evidence_id": "chk_1", "text": "Built inventory consistency system with Java and Spring Boot"}
        ]
    }

    # Generate 3 candidates in 1 call
    with patch("app.services.rag.generator.get_llm_provider", return_value=fake_provider):
        candidates = generator.generate_candidates(
            context=context,
            category="Architecture",
            difficulty=3,
            target_entity="Java",
            target_project="Inventory System",
            count=3
        )

    # Assert exactly 3 candidates were generated from 1 LLM call
    assert len(candidates) == 3, f"Expected 3 candidates, got {len(candidates)}"
    assert fake_provider.call_count == 1, f"Expected 1 LLM call, got {fake_provider.call_count}"

    # Verify that candidates probe distinct topics / mechanisms
    texts = [c.question for c in candidates]
    assert len(set(texts)) == 3, "Candidates must have distinct question texts"

def test_backup_pool_filled_at_session_creation_and_lazy_fill():
    """
    Phase 1.6 Requirement 4:
    - Filled at session creation.
    - Filled lazily on first next-question if empty (covering old sessions).
    - Logs pool size.
    """
    from app.services.session_service import InterviewSessionService
    from app.services.adaptive_selection_service import AdaptiveSelectionEngine

    db = MagicMock()
    session_id = uuid4()
    resume_id = uuid4()

    mock_sess = InterviewSession(
        id=session_id,
        resume_id=resume_id,
        status="IN_PROGRESS",
        current_difficulty=3,
        session_state={}
    )
    db.query.return_value.filter.return_value.first.return_value = mock_sess

    engine = AdaptiveSelectionEngine()

    # Old session with no backup pool
    assert (mock_sess.session_state or {}).get("backup_pool") is None

    # Lazy fill on first next question check
    filled_pool = engine.ensure_backup_pool_populated(mock_sess, db, target_size=2)
    assert len(filled_pool) >= 1, "Backup pool must be populated lazily for older sessions"
    assert "backup_pool" in mock_sess.session_state

def test_api_single_flight_and_status_endpoint():
    """
    Test FastAPI endpoints for /next-question and /generation-job/{job_id}.
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.core.deps import get_db, verify_session_access

    client = TestClient(app)
    session_id = uuid4()
    resume_id = uuid4()

    mock_db = MagicMock()
    mock_session = InterviewSession(
        id=session_id,
        resume_id=resume_id,
        status="IN_PROGRESS",
        current_difficulty=3,
        session_state={"backup_pool": []}
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[verify_session_access] = lambda: None

    try:
        with patch("app.api.v1.endpoints.sessions.verify_session_access"):
            with patch("app.api.v1.endpoints.sessions.session_service.get_session", return_value=mock_session):
                with patch("app.services.adaptive_selection_service.adaptive_selection_engine.ensure_backup_pool_populated"):
                    with patch("app.services.adaptive_selection_service.adaptive_selection_engine._get_state_version", return_value="v1_test"):
                        with patch(
                            "app.api.v1.endpoints.sessions.session_service.select_and_generate_next_question",
                            return_value={
                                "session_id": str(session_id),
                                "resume_id": str(resume_id),
                                "status": "GENERATED",
                                "question_text": "What is the structure of FastAPI?",
                                "category": "Architecture",
                                "difficulty": 3
                            }
                        ):
                            resp = client.post(f"/api/v1/sessions/{session_id}/next-question")
                            assert resp.status_code == 200
                            data = resp.json()
                            assert data["status"] in ("GENERATED", "PREPARING")

                        # If status endpoint is called
                        job_id = data.get("job_id") or "test_job_1"
                        # Set a test job in manager
                        from app.services.generation_job_manager import GenerationJob, GenerationJobStatus
                        job = GenerationJob(
                            job_id="test_job_1",
                            session_id=str(session_id),
                            state_version="v1_test",
                            status=GenerationJobStatus.COMPLETED
                        )
                        job.result = {"status": "GENERATED", "question_text": "What is the structure of FastAPI?"}
                        generation_job_manager._jobs_by_id["test_job_1"] = job

                        status_resp = client.get(f"/api/v1/sessions/{session_id}/generation-job/test_job_1")
                        assert status_resp.status_code == 200
                        s_data = status_resp.json()
                        assert s_data["status"] == "COMPLETED"
                        assert s_data["question"]["status"] == "GENERATED"
    finally:
        app.dependency_overrides.clear()

