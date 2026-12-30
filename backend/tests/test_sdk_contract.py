import pytest
from unittest.mock import MagicMock, patch
from uuid import uuid4

from app.core.config import settings
from app.services.llm.fake import SDKContractFakeProvider
from app.services.rag.rag_pipeline import RAGPipeline
from app.schemas.rag import QuestionGenerationRequest

def test_fake_provider_enforces_10s_minimum_deadline():
    """Verify that the SDKContractFakeProvider raises exact 400 error when timeout < 10s."""
    fake = SDKContractFakeProvider()

    # Under 10s -> must raise 400 INVALID_ARGUMENT
    for short_t in [2.5, 4.0, 8.0, 9.9]:
        with pytest.raises(ValueError) as exc:
            fake.generate_structured(
                prompt="Generate question",
                system_instruction="System",
                timeout=short_t
            )
        assert "400 INVALID_ARGUMENT" in str(exc.value)
        assert "Minimum allowed deadline is 10s" in str(exc.value)

    # At or above 10s -> must succeed
    res = fake.generate_structured(
        prompt="Generate question for Target Entity Focus: FastAPI",
        system_instruction="System",
        timeout=10.0
    )
    assert res.parsed_json is not None
    assert fake.call_count == 5

@pytest.mark.live
def test_gemini_live_smoke():
    """Live smoke test making one tiny real Gemini call (only runs if API key is present)."""
    if not settings.LLM_API_KEY:
        pytest.skip("LLM_API_KEY not configured for live test.")

    from app.services.llm.gemini import GeminiProvider
    provider = GeminiProvider(
        api_key=settings.LLM_API_KEY,
        model_name="gemini-3.1-flash-lite",
        timeout=15.0
    )
    result = provider.generate_structured(
        prompt="Output valid JSON with key 'status' equal to 'ok'.",
        system_instruction="You are a JSON generator. Output valid JSON only.",
        timeout=15.0
    )
    assert result.parsed_json is not None
    assert result.parsed_json.get("status") == "ok" or "status" in result.parsed_json

def test_phase1_deadline_pipeline_passes_contract_to_provider():
    """
    Contract test: RAG pipeline must NEVER pass a timeout < 10.0s to the LLM provider,
    even under tight session budgets or Attempt 2 retries.
    On the un-fixed code, this test fails because rag_pipeline passes call_timeout = min(30, remaining_budget)
    which drops below 10s.
    """
    resume_id = uuid4()
    session_id = uuid4()

    mock_resume = MagicMock(id=resume_id)
    mock_session = MagicMock(id=session_id, resume_id=resume_id)

    db = MagicMock()
    def mock_query(model):
        q = MagicMock()
        from app.models.resume import Resume
        from app.models.interview import InterviewSession
        if model == Resume:
            q.filter.return_value.first.return_value = mock_resume
        elif model == InterviewSession:
            q.filter.return_value.first.return_value = mock_session
        else:
            q.filter.return_value.first.return_value = None
        q.filter.return_value.count.return_value = 1
        q.filter.return_value.all.return_value = []
        return q
    db.query.side_effect = mock_query

    pipeline = RAGPipeline()
    fake_provider = SDKContractFakeProvider(simulated_latency_s=0.01)

    mock_cached_resume = MagicMock()
    mock_cached_resume.chunks = [MagicMock(project="IntervAI", chunk_text="FastAPI backend", id=uuid4())]
    mock_cached_resume.allowed_projects = ["IntervAI"]
    mock_cached_resume.relationships = []
    mock_cached_resume.allowed_entities = ["FastAPI"]
    mock_cached_resume.claims_map = {}
    mock_cached_resume.rels_map = {}

    req = QuestionGenerationRequest(
        category="Implementation",
        difficulty=3,
        target_project="IntervAI",
        target_entity="FastAPI",
        session_id=session_id
    )

    with patch("app.services.rag.rag_pipeline.get_or_build_resume_cache", return_value=mock_cached_resume):
        with patch("app.services.rag.generator.get_llm_provider", return_value=fake_provider):
                with patch("app.services.rag.rag_pipeline.embedding_service.embed_query", return_value=[0.1]*384):
                    with patch("app.services.rag.rag_pipeline.VectorRetriever.retrieve", return_value=[MagicMock(text="FastAPI evidence", score=0.9)]):
                        with patch("app.services.rag.rag_pipeline.GraphRetriever.retrieve", return_value=[]):
                            with patch("app.services.rag.rag_pipeline.BM25LexicalRetriever.retrieve", return_value=[]):
                                with patch("app.services.rag.rag_pipeline.HybridRetriever.fuse_and_rank", return_value=[MagicMock(text="FastAPI evidence", score=0.9)]):
                                    with patch("app.services.rag.rag_pipeline.context_assembler.assemble", return_value={"selected_evidence_items": [{"evidence_id": "ev_1", "text": "IntervAI FastAPI backend architecture"}]}):
                                        # Run with tight deadline budget of 8.0s (less than 10s SDK minimum)
                                        resp = pipeline.generate_grounded_question(
                                            resume_id=resume_id,
                                            req=req,
                                            db=db,
                                            deadline_seconds=8.0,
                                            persist=False
                                        )

    # Verify that the provider was called
    assert fake_provider.call_count >= 1, "Expected LLM provider to be invoked."
    # Contract guarantee: Every single timeout sent to the provider MUST be >= 10.0s (or None)
    for t_sent in fake_provider.timeouts_received:
        assert t_sent is None or t_sent >= 10.0, (
            f"VIOLATION OF SDK CONTRACT: Provider was called with timeout={t_sent}s (< 10.0s minimum allowed by Google GenAI SDK)!"
        )
    assert resp.validation_status == "ACCEPTED", f"Expected question generation to succeed, but got {resp.validation_status}: {resp.message}"
