import pytest
from unittest.mock import MagicMock, patch
from uuid import uuid4
from datetime import datetime

from app.services.adaptive_selection_service import (
    AdaptiveSelectionEngine,
    AdaptiveStrategyType,
    NextQuestionSelectionResult,
)
from app.models.interview import InterviewSession, InterviewQuestion
from app.schemas.rag import QuestionOutputSchema, QuestionGenerationResponse


class TestPhase1BackupPool:
    """Tests for Phase 1.2: Backup question pool."""

    def test_backup_pool_served_when_deadline_or_generation_fails(self):
        """1.2: If deadline expires or generation fails, serve a backup instead of returning error."""
        session_id = uuid4()
        resume_id = uuid4()
        backup_q_id = uuid4()

        backup_item = {
            "question_id": str(backup_q_id),
            "question": {
                "question": "How do you structure microservices communication using message brokers?",
                "category": "Architecture",
                "difficulty": 3,
                "grounding_score": 0.9,
                "relevance_score": 0.9,
                "technical_quality_score": 0.9,
                "trace_id": "trc_backup_1",
                "evidence_ids": ["chk_kafka"],
                "evidence_text": "Kafka event-driven architecture.",
                "rationale": "Backup question"
            },
            "selection": {
                "strategy": "UNCOVERED_TOPIC",
                "target_topic": "Kafka",
                "target_entity": "Kafka",
                "category": "Architecture",
                "difficulty": 3,
                "rationale": "Breadth backup"
            },
            "difficulty": 3,
            "topic": "Kafka",
            "consumed": False
        }

        session = InterviewSession(
            id=session_id,
            resume_id=resume_id,
            status="IN_PROGRESS",
            current_difficulty=3,
            total_questions=1,
            session_state={
                "backup_pool": [backup_item],
                "knowledge_state": {
                    "topics": {"Kafka": {"questions_asked_count": 0, "coverage_status": "NOT_CONSIDERED"}},
                    "projects": {}, "relationships": [], "claims": [], "knowledge_gaps": []
                }
            }
        )

        db = MagicMock()
        db.bind.dialect.name = "postgresql"
        db.query.return_value.filter.return_value.with_for_update.return_value.first.return_value = session
        db.query.return_value.filter.return_value.first.return_value = session
        db.query.return_value.filter.return_value.all.return_value = []
        db.query.return_value.filter.return_value.count.return_value = 1

        engine = AdaptiveSelectionEngine()

        target_sel = NextQuestionSelectionResult(
            strategy=AdaptiveStrategyType.UNCOVERED_TOPIC,
            target_topic="Kafka",
            target_entity="Kafka",
            category="Architecture",
            difficulty=3,
            rationale="Selecting Kafka"
        )

        # Simulate RAG generation failing / timing out
        failed_rag_resp = QuestionGenerationResponse(
            resume_id=resume_id,
            request_id="req_fail",
            trace_id="trc_fail",
            question_id=None,
            question=None,
            validation_status="REJECTED",
            message="No candidate evidence available.",
            attempts_count=2,
            latencies_ms={"total_ms": 12000.0}
        )

        with patch.object(engine, "determine_next_question_target", return_value=target_sel):
            with patch("app.services.adaptive_selection_service.rag_pipeline.generate_grounded_question", return_value=failed_rag_resp):
                resp = engine.select_and_generate_next_question(session_id, db)

        assert resp.status == "GENERATED", f"Expected backup question to be served, got {resp.status}"
        assert resp.question_id == backup_q_id
        assert "microservices" in resp.question_text.lower()
        # Verify backup item was marked consumed
        pool = session.session_state.get("backup_pool", [])
        assert all(b.get("consumed") for b in pool if b.get("question_id") == str(backup_q_id))

    def test_returns_still_preparing_only_if_backup_pool_is_empty(self):
        """1.2: If deadline expires and backup pool is empty, return recoverable 'PREPARING' status."""
        session_id = uuid4()
        resume_id = uuid4()

        session = InterviewSession(
            id=session_id,
            resume_id=resume_id,
            status="IN_PROGRESS",
            current_difficulty=3,
            total_questions=1,
            session_state={
                "backup_pool": [],  # Empty pool!
                "knowledge_state": {
                    "topics": {"Kafka": {"questions_asked_count": 0, "coverage_status": "NOT_CONSIDERED"}},
                    "projects": {}, "relationships": [], "claims": [], "knowledge_gaps": []
                }
            }
        )

        db = MagicMock()
        db.bind.dialect.name = "postgresql"
        db.query.return_value.filter.return_value.with_for_update.return_value.first.return_value = session
        db.query.return_value.filter.return_value.first.return_value = session
        db.query.return_value.filter.return_value.all.return_value = []
        db.query.return_value.filter.return_value.count.return_value = 1

        engine = AdaptiveSelectionEngine()

        target_sel = NextQuestionSelectionResult(
            strategy=AdaptiveStrategyType.UNCOVERED_TOPIC,
            target_topic="Kafka",
            target_entity="Kafka",
            category="Architecture",
            difficulty=3,
            rationale="Selecting Kafka"
        )

        failed_rag_resp = QuestionGenerationResponse(
            resume_id=resume_id,
            request_id="req_fail",
            trace_id="trc_fail",
            question_id=None,
            question=None,
            validation_status="REJECTED",
            message="No candidate evidence available.",
            attempts_count=2,
            latencies_ms={"total_ms": 12000.0}
        )

        with patch.object(engine, "determine_next_question_target", return_value=target_sel):
            with patch("app.services.adaptive_selection_service.rag_pipeline.generate_grounded_question", return_value=failed_rag_resp):
                resp = engine.select_and_generate_next_question(session_id, db)

        assert resp.status == "PREPARING"
        assert "preparing" in resp.message.lower()
