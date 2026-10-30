import time
import threading
import pytest
from unittest.mock import MagicMock, patch
from uuid import uuid4
from datetime import datetime, timezone

from app.services.adaptive_selection_service import (
    AdaptiveSelectionEngine,
    AdaptiveStrategyType,
    NextQuestionSelectionResult,
)
from app.models.interview import InterviewSession, InterviewQuestion
from app.schemas.rag import QuestionOutputSchema, QuestionGenerationResponse


class TestPhase1Q1Race:
    """Tests for Phase 1.5: Question 1 generation race condition handling."""

    def test_next_question_awaits_in_flight_q1_generation(self):
        """1.5: If user requests next question while Q1 pre-generation is in flight, await it up to budget and consume it."""
        session_id = uuid4()
        resume_id = uuid4()
        q1_id = uuid4()

        # Session has in-flight prefetch marker
        session = InterviewSession(
            id=session_id,
            resume_id=resume_id,
            status="IN_PROGRESS",
            current_difficulty=3,
            total_questions=0,
            session_state={
                "prefetch_in_flight": {
                    "started_at": time.time(),
                    "state_version": "q:0_ans:0_eval:0_diff:3"
                },
                "knowledge_state": {
                    "topics": {"FastAPI": {"questions_asked_count": 0, "coverage_status": "NOT_CONSIDERED"}},
                    "projects": {}, "relationships": [], "claims": [], "knowledge_gaps": []
                }
            }
        )

        db = MagicMock()
        db.bind.dialect.name = "postgresql"
        db.query.return_value.filter.return_value.with_for_update.return_value.first.return_value = session
        db.query.return_value.filter.return_value.first.return_value = session
        db.query.return_value.filter.return_value.all.return_value = []
        db.query.return_value.filter.return_value.count.return_value = 0

        engine = AdaptiveSelectionEngine()

        # Simulate background thread finishing Q1 after 0.2s
        def complete_background_q1():
            time.sleep(0.2)
            session.session_state.pop("prefetch_in_flight", None)
            session.session_state["prefetched_question"] = {
                "question_id": str(q1_id),
                "question": {
                    "question": "What is dependency injection in FastAPI?",
                    "category": "Fundamentals",
                    "difficulty": 3,
                    "grounding_score": 0.95,
                    "relevance_score": 0.95,
                    "technical_quality_score": 0.95,
                    "trace_id": "trc_q1",
                    "evidence_ids": ["chk_fastapi"],
                    "evidence_text": "FastAPI dependency injection.",
                    "rationale": "Q1 prefetch"
                },
                "selection": {
                    "strategy": "UNCOVERED_TOPIC",
                    "target_topic": "FastAPI",
                    "target_entity": "FastAPI",
                    "category": "Fundamentals",
                    "difficulty": 3,
                    "rationale": "First question"
                },
                "knowledge_state_version": "q:0_ans:0_eval:0_diff:3",
                "difficulty": 3,
                "strategy": "UNCOVERED_TOPIC",
                "created_at": datetime.now(timezone.utc).isoformat(),
                "consumed": False
            }

        thread = threading.Thread(target=complete_background_q1)
        thread.start()

        target_sel = NextQuestionSelectionResult(
            strategy=AdaptiveStrategyType.UNCOVERED_TOPIC,
            target_topic="FastAPI",
            target_entity="FastAPI",
            category="Fundamentals",
            difficulty=3,
            rationale="First question"
        )

        with patch.object(engine, "determine_next_question_target", return_value=target_sel):
            resp = engine.select_and_generate_next_question(session_id, db)

        thread.join()

        assert resp.status == "GENERATED"
        assert resp.question_id == q1_id
        assert resp.question_text == "What is dependency injection in FastAPI?"
        assert resp.latencies_ms.get("prefetch_hit") == 1.0
