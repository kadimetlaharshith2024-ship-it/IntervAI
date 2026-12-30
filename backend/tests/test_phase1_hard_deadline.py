import time
import pytest
from unittest.mock import MagicMock, patch
from uuid import uuid4

from app.core.config import settings
from app.services.rag.rag_pipeline import RAGPipeline, rag_pipeline
from app.schemas.rag import QuestionGenerationRequest


class TestPhase1HardDeadline:
    """Tests for Phase 1.3: Hard deadline enforcement and slow provider behavior."""

    def test_slow_provider_never_exceeds_budget_plus_tolerance(self):
        """1.3: Total RAG execution time with a slow provider must not exceed deadline (12s) + tolerance (0.5s)."""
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

        # Mock cached resume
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

        # Simulate slow LLM generation taking 7.0s on attempt 1
        def slow_generate(*args, **kwargs):
            time.sleep(1.0)  # We test the budget logic with a controlled sleep
            raise ValueError("Candidate rejected: Simulated retryable rejection.")

        with patch("app.services.rag.rag_pipeline.get_or_build_resume_cache", return_value=mock_cached_resume):
            with patch("app.services.rag.rag_pipeline.question_generator.generate", side_effect=slow_generate):
                with patch("app.services.rag.rag_pipeline.embedding_service.embed_query", return_value=[0.1]*384):
                    with patch("app.services.rag.rag_pipeline.VectorRetriever.retrieve", return_value=[MagicMock(text="FastAPI evidence", score=0.9)]):
                        with patch("app.services.rag.rag_pipeline.GraphRetriever.retrieve", return_value=[]):
                            with patch("app.services.rag.rag_pipeline.BM25LexicalRetriever.retrieve", return_value=[]):
                                with patch("app.services.rag.rag_pipeline.HybridRetriever.fuse_and_rank", return_value=[MagicMock(text="FastAPI evidence", score=0.9)]):
                                    with patch("app.services.rag.rag_pipeline.context_assembler.assemble", return_value={"selected_evidence_items": [{"evidence_id": "ev_1", "text": "FastAPI"}]}):
                                        t_start = time.perf_counter()
                                        resp = pipeline.generate_grounded_question(
                                            resume_id=resume_id,
                                            req=req,
                                            db=db,
                                            deadline_seconds=2.5,  # Strict tight deadline for test speed
                                            persist=False
                                        )
                                        elapsed = time.perf_counter() - t_start

        # Elapsed must not overshoot budget + tolerance (0.5s)
        assert elapsed <= 2.5 + 0.5, f"Execution elapsed {elapsed:.2f}s exceeded deadline 2.5s + 0.5s tolerance"
        assert resp.validation_status == "REJECTED"

    def test_no_new_attempt_if_remaining_budget_less_than_min_llm_budget(self):
        """1.3: Aborts new attempt immediately if remaining budget < MIN_LLM_CALL_BUDGET (2.5s)."""
        resume_id = uuid4()
        req = QuestionGenerationRequest(category="Implementation", difficulty=3)
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = MagicMock(id=resume_id)
        db.query.return_value.filter.return_value.count.return_value = 1
        db.query.return_value.filter.return_value.all.return_value = []

        pipeline = RAGPipeline()

        # Start with global start time 10.5 seconds ago (so remaining in 12s budget is only 1.5s < 2.5s)
        t_global_start = time.perf_counter() - 10.5

        with patch("app.services.rag.rag_pipeline.get_or_build_resume_cache") as mock_cache:
            mock_cached_resume = MagicMock()
            mock_cached_resume.chunks = [MagicMock(project="P", chunk_text="T", id=uuid4())]
            mock_cached_resume.allowed_projects = ["P"]
            mock_cached_resume.relationships = []
            mock_cached_resume.allowed_entities = ["T"]
            mock_cached_resume.claims_map = {}
            mock_cached_resume.rels_map = {}
            mock_cache.return_value = mock_cached_resume

            with patch("app.services.rag.rag_pipeline.question_generator.generate") as mock_gen:
                resp = pipeline.generate_grounded_question(
                    resume_id=resume_id,
                    req=req,
                    db=db,
                    deadline_seconds=12.0,
                    t_global_start=t_global_start,
                    persist=False
                )

                # Question generator must NOT have been called because remaining budget (1.5s) < MIN_LLM_CALL_BUDGET (2.5s)
                assert mock_gen.call_count == 0, "Question generator should not be invoked when remaining budget < 2.5s"
                assert resp.validation_status == "REJECTED"
