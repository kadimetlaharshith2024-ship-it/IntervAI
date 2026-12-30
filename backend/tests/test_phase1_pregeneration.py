import pytest
from unittest.mock import MagicMock, patch
from uuid import uuid4
from datetime import datetime, timezone

from app.core.config import settings
from app.services.adaptive_selection_service import (
    AdaptiveSelectionEngine,
    AdaptiveSelectionConfig,
    AdaptiveStrategyType,
    NextQuestionSelectionResult,
)
from app.models.interview import InterviewSession, InterviewQuestion, InterviewAnswer
from app.models.relationship import Relationship
from app.models.skill import ResumeSkill, Skill
from app.schemas.rag import QuestionOutputSchema, QuestionGenerationResponse
from app.schemas.adaptive_selection import AdaptiveNextQuestionResponse


class TestPhase1Pregeneration:
    """Tests for Phase 1.1: Next-question pre-generation and follow-up support."""

    def test_prefetch_enabled_by_default_in_config(self):
        """1.1: PREFETCH_ENABLED must be enabled by default in settings."""
        assert settings.PREFETCH_ENABLED is True, "PREFETCH_ENABLED should be True by default"

    def test_prefetch_supports_followup_strategies(self):
        """1.1: Prefetch must support follow-up strategies (e.g. GAP_FOLLOW_UP), not only breadth."""
        session_id = uuid4()
        resume_id = uuid4()
        session = InterviewSession(
            id=session_id,
            resume_id=resume_id,
            status="IN_PROGRESS",
            current_difficulty=3,
            total_questions=1,
            session_state={
                "metadata": {"prefetch_enabled": True},
                "knowledge_state": {"topics": {}, "projects": {}, "relationships": [], "claims": [], "knowledge_gaps": []}
            }
        )

        db = MagicMock()
        db.bind.dialect.name = "postgresql"
        db.query.return_value.filter.return_value.with_for_update.return_value.first.return_value = session
        db.query.return_value.filter.return_value.first.return_value = session
        db.query.return_value.filter.return_value.count.return_value = 1

        engine = AdaptiveSelectionEngine()

        follow_up_selection = NextQuestionSelectionResult(
            strategy=AdaptiveStrategyType.GAP_FOLLOW_UP,
            target_topic="PostgreSQL",
            target_entity="PostgreSQL",
            category="Implementation",
            difficulty=3,
            rationale="Testing gap follow-up prefetch",
            is_follow_up=True
        )

        rag_output = QuestionOutputSchema(
            question="How do you handle connection pooling under high concurrency in PostgreSQL?",
            category="Implementation",
            difficulty=3,
            grounding_score=0.95,
            relevance_score=0.95,
            technical_quality_score=0.95,
            trace_id="trc_pf_followup",
            evidence_ids=["chk_pg"],
            evidence_text="PostgreSQL connection pooling.",
            rationale="Gap follow-up rationale"
        )
        rag_resp = QuestionGenerationResponse(
            resume_id=resume_id,
            request_id="req_pf",
            trace_id="trc_pf_followup",
            question_id=uuid4(),
            question=rag_output,
            validation_status="ACCEPTED",
            message="Prefetch generation succeeded",
            attempts_count=1,
            latencies_ms={"total_ms": 120.0}
        )

        with patch.object(engine, "determine_next_question_target", return_value=follow_up_selection):
            with patch("app.services.adaptive_selection_service.rag_pipeline.generate_grounded_question", return_value=rag_resp):
                expected_version = "q:1_ans:1_eval:1_diff:3"
                engine.execute_prefetch(session_id, expected_version, db)

        # Session state must have prefetched question stored even for follow-up strategy
        prefetched = session.session_state.get("prefetched_question")
        assert prefetched is not None, "Prefetch should not be aborted for follow-up strategies"
        assert prefetched["strategy"] == AdaptiveStrategyType.GAP_FOLLOW_UP.value
        assert prefetched["question"]["question"] == rag_output.question

    def test_prefetch_consumed_for_followup_strategy(self):
        """1.1: When next question target is a follow-up, matching prefetch cache is consumed instantly."""
        session_id = uuid4()
        resume_id = uuid4()
        q_id = uuid4()

        session = InterviewSession(
            id=session_id,
            resume_id=resume_id,
            status="IN_PROGRESS",
            current_difficulty=3,
            total_questions=1,
            session_state={
                "metadata": {"prefetch_enabled": True},
                "knowledge_state": {
                    "topics": {"PostgreSQL": {"questions_asked_count": 1, "coverage_status": "QUESTION_ASKED"}},
                    "projects": {}, "relationships": [], "claims": [], "knowledge_gaps": []
                },
                "prefetched_question": {
                    "question_id": str(q_id),
                    "question": {
                        "question": "How do you handle connection pooling under high concurrency in PostgreSQL?",
                        "category": "Implementation",
                        "difficulty": 3,
                        "grounding_score": 0.95,
                        "relevance_score": 0.95,
                        "technical_quality_score": 0.95,
                        "trace_id": "trc_pf_followup",
                        "evidence_ids": ["chk_pg"],
                        "evidence_text": "PostgreSQL connection pooling.",
                        "rationale": "Gap follow-up rationale"
                    },
                    "selection": {
                        "strategy": "GAP_FOLLOW_UP",
                        "target_topic": "PostgreSQL",
                        "target_entity": "PostgreSQL",
                        "category": "Implementation",
                        "difficulty": 3,
                        "rationale": "Gap follow-up",
                        "is_follow_up": True
                    },
                    "knowledge_state_version": "q:1_ans:1_eval:1_diff:3",
                    "difficulty": 3,
                    "strategy": "GAP_FOLLOW_UP",
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "consumed": False
                }
            }
        )

        db = MagicMock()
        db.bind.dialect.name = "postgresql"
        db.query.return_value.filter.return_value.with_for_update.return_value.first.return_value = session
        db.query.return_value.filter.return_value.first.return_value = session
        db.query.return_value.filter.return_value.count.side_effect = [
            1,  # existing questions
            1,  # q_cnt
            1,  # ans_cnt
            1,  # eval_cnt
            1,  # next q_cnt
            1,  # next ans_cnt
            1,  # next eval_cnt
        ]
        db.query.return_value.filter.return_value.all.return_value = []
        db.query.return_value.filter.return_value.order_by.return_value.all.return_value = []

        engine = AdaptiveSelectionEngine()

        follow_up_selection = NextQuestionSelectionResult(
            strategy=AdaptiveStrategyType.GAP_FOLLOW_UP,
            target_topic="PostgreSQL",
            target_entity="PostgreSQL",
            category="Implementation",
            difficulty=3,
            rationale="Gap follow-up",
            is_follow_up=True
        )

        with patch.object(engine, "determine_next_question_target", return_value=follow_up_selection):
            resp = engine.select_and_generate_next_question(session_id, db)

            assert resp.status == "GENERATED"
            assert resp.question_id == q_id
            assert resp.latencies_ms.get("prefetch_hit") == 1.0
            assert "prefetched_question" not in session.session_state

    def test_idempotent_double_submit_does_not_duplicate_or_skip_turn(self):
        """1.1: Double-calling next-question when un-answered question exists returns the same question."""
        session_id = uuid4()
        resume_id = uuid4()
        existing_q = InterviewQuestion(
            id=uuid4(),
            session_id=session_id,
            resume_id=resume_id,
            question_text="Existing active question?",
            category="Architecture",
            difficulty=3
        )

        session = InterviewSession(
            id=session_id,
            resume_id=resume_id,
            status="IN_PROGRESS",
            current_difficulty=3,
            total_questions=1,
            session_state={}
        )

        db = MagicMock()
        db.bind.dialect.name = "postgresql"

        def query_mock(model, *args):
            q = MagicMock()
            if model == InterviewSession:
                q.filter.return_value.with_for_update.return_value.first.return_value = session
                q.filter.return_value.first.return_value = session
            elif model == InterviewQuestion:
                q.filter.return_value.order_by.return_value.all.return_value = [existing_q]
                q.filter.return_value.all.return_value = [existing_q]
                q.filter.return_value.first.return_value = existing_q
                q.filter.return_value.count.return_value = 1
            elif model == InterviewAnswer:
                q.filter.return_value.first.return_value = None
                q.filter.return_value.all.return_value = []
                q.filter.return_value.count.return_value = 0
            elif model == Relationship:
                q.filter.return_value.all.return_value = []
            elif model in (ResumeSkill, Skill):
                q.join.return_value.filter.return_value.all.return_value = []
            else:
                q.filter.return_value.first.return_value = None
                q.filter.return_value.all.return_value = []
                q.filter.return_value.count.return_value = 0
            return q

        db.query.side_effect = query_mock

        engine = AdaptiveSelectionEngine()
        resp = engine.select_and_generate_next_question(session_id, db)

        assert resp.status == "GENERATED"
        assert resp.question_id == existing_q.id
        assert resp.question_text == existing_q.question_text
        # total_questions should remain 1, not incremented to 2!
        assert session.total_questions == 1
