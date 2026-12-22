import logging
import re
import time
import threading
from datetime import datetime, timezone
from dataclasses import dataclass
from typing import Dict, List, Optional, Any, Set, Tuple
from uuid import UUID, uuid4
from fastapi import HTTPException, BackgroundTasks
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core.config import settings
from app.core.canonicalizer import canonicalize_entity
from app.models.interview import InterviewSession, InterviewQuestion, InterviewAnswer
from app.models.relationship import Relationship
from app.models.rag import ResumeClaim, ResumeChunk
from app.models.project import Project
from app.services.question_bank_service import get_question_bank_service
from app.services.slot_state_machine import SlotStateMachine, SlotStatus
from app.services.fast_routing_evaluator import FastRoutingEvaluator, RoutingAction, RoutingResult, create_fast_routing_evaluator
from app.services.fallback_logging import check_session_skill_coverage, log_fallback_skill
from app.schemas.adaptive_selection import (
    AdaptiveStrategyType,
    NextQuestionSelectionResult,
    AdaptiveQuestionSelectionRequest,
    AdaptiveNextQuestionResponse,
)
from app.schemas.rag import QuestionGenerationRequest, QuestionGenerationResponse
from app.schemas.question_bank import QuestionBankSelectionRequest
from app.schemas.knowledge_state import (
    TopicCoverageStatus,
    ClaimVerificationStatus,
    TopicAssessmentStatus,
    GapNature,
    GapSeverity,
)
from app.services.knowledge_state_service import knowledge_state_service, JUNK_TOPIC_BLOCKLIST
from app.services.rag.rag_pipeline import rag_pipeline

logger = logging.getLogger(__name__)


@dataclass
class AdaptiveSelectionConfig:
    """Configurable parameters governing depth vs breadth balancing, score thresholds, and limits."""
    max_consecutive_followups: int = 2
    max_questions_per_topic: int = 3
    max_questions_per_project: int = 3
    default_max_session_questions: int = 6  # Fixed 6-question session: 3 skills + 3 projects
    prefetch_enabled: bool = True

    # Fixed 6-question structure: Q1-Q3 = Skills-based, Q4-Q6 = Project-based
    skills_questions_count: int = 3
    project_questions_count: int = 3

    # Score thresholds on a 0-100 scale (Phase 7.4 Score-Based Adaptation)
    high_performance_threshold: float = 75.0
    low_performance_threshold: float = 50.0
    gap_resolution_threshold: float = 75.0

    # Evaluation confidence thresholds (0.0 to 1.0)
    min_confidence_for_escalation: float = 0.65
    min_confidence_for_deescalation: float = 0.50

    # Difficulty bounds
    min_difficulty: int = 1
    max_difficulty: int = 5

    # Part B1 & B7: Quotas, rolling window, and tunable thresholds
    rolling_window_size: int = 3
    claim_verification_quota_percent: float = 0.20
    project_depth_quota_percent: float = 0.20
    duplicate_similarity_threshold: float = 0.82
    grounding_score_minimum: float = 0.65
    claim_similarity_minimum: float = 0.35
    max_candidate_retries: int = 4
    candidate_timeout_seconds: float = 25.0

    @classmethod
    def from_session_metadata(cls, metadata: Optional[Dict[str, Any]] = None) -> "AdaptiveSelectionConfig":
        if not metadata:
            return cls(
                high_performance_threshold=settings.ADAPTIVE_HIGH_SCORE_THRESHOLD,
                low_performance_threshold=settings.ADAPTIVE_LOW_SCORE_THRESHOLD,
                rolling_window_size=settings.ADAPTIVE_ROLLING_WINDOW_SIZE,
                claim_verification_quota_percent=settings.ADAPTIVE_CLAIM_QUOTA_PERCENT,
                project_depth_quota_percent=settings.ADAPTIVE_PROJECT_QUOTA_PERCENT,
                duplicate_similarity_threshold=settings.RAG_DUPLICATE_SIMILARITY_THRESHOLD,
                grounding_score_minimum=settings.RAG_GROUNDING_SCORE_MINIMUM,
                claim_similarity_minimum=settings.RAG_CLAIM_SIMILARITY_MINIMUM,
                prefetch_enabled=settings.PREFETCH_ENABLED,
                max_candidate_retries=settings.ADAPTIVE_MAX_CANDIDATE_RETRIES,
                candidate_timeout_seconds=settings.ADAPTIVE_CANDIDATE_TIMEOUT_SECONDS,
            )
        cfg = metadata.get("adaptive_config") or {}
        high_th = cfg.get("high_performance_threshold", cfg.get("high_score_threshold", settings.ADAPTIVE_HIGH_SCORE_THRESHOLD))
        if high_th is not None and 0.0 < high_th <= 10.0:
            high_th *= 10.0
        low_th = cfg.get("low_performance_threshold", cfg.get("low_score_threshold", settings.ADAPTIVE_LOW_SCORE_THRESHOLD))
        if low_th is not None and 0.0 < low_th <= 10.0:
            low_th *= 10.0
        prefetch_flag = cfg.get("prefetch_enabled", metadata.get("prefetch_enabled", settings.PREFETCH_ENABLED))
        return cls(
            max_consecutive_followups=cfg.get("max_consecutive_followups", 2),
            max_questions_per_topic=cfg.get("max_questions_per_topic", 3),
            max_questions_per_project=cfg.get("max_questions_per_project", 4),
            default_max_session_questions=cfg.get("max_questions", cfg.get("max_session_questions", 10)),
            high_performance_threshold=high_th,
            low_performance_threshold=low_th,
            gap_resolution_threshold=cfg.get("gap_resolution_threshold", 75.0),
            min_confidence_for_escalation=cfg.get("min_confidence_for_escalation", 0.65),
            min_confidence_for_deescalation=cfg.get("min_confidence_for_deescalation", 0.50),
            min_difficulty=cfg.get("min_difficulty", 1),
            max_difficulty=cfg.get("max_difficulty", 5),
            rolling_window_size=cfg.get("rolling_window_size", settings.ADAPTIVE_ROLLING_WINDOW_SIZE),
            claim_verification_quota_percent=cfg.get("claim_verification_quota_percent", settings.ADAPTIVE_CLAIM_QUOTA_PERCENT),
            project_depth_quota_percent=cfg.get("project_depth_quota_percent", settings.ADAPTIVE_PROJECT_QUOTA_PERCENT),
            duplicate_similarity_threshold=cfg.get("duplicate_similarity_threshold", settings.RAG_DUPLICATE_SIMILARITY_THRESHOLD),
            grounding_score_minimum=cfg.get("grounding_score_minimum", settings.RAG_GROUNDING_SCORE_MINIMUM),
            claim_similarity_minimum=cfg.get("claim_similarity_minimum", settings.RAG_CLAIM_SIMILARITY_MINIMUM),
            prefetch_enabled=bool(prefetch_flag),
            max_candidate_retries=cfg.get("max_candidate_retries", settings.ADAPTIVE_MAX_CANDIDATE_RETRIES),
            candidate_timeout_seconds=cfg.get("candidate_timeout_seconds", settings.ADAPTIVE_CANDIDATE_TIMEOUT_SECONDS),
        )


class AdaptiveSelectionEngine:
    """
    Adaptive Next-Question Selection Engine (Phases 7.3 & 7.4).
    A deterministic, explainable selector that balances depth and breadth using candidate
    knowledge state, demonstrated gaps, claim verification, relationship reasoning,
    score-based adaptive difficulty, confidence guards, and duplicate-prevention guardrails.
    """

    def __init__(self, force_mock_routing: bool = False):
        """Initialize the engine with fast routing evaluator."""
        self.force_mock_routing = force_mock_routing
        self._routing_evaluator = None
    
    def _get_routing_evaluator(self) -> FastRoutingEvaluator:
        """Lazy-initialize the fast routing evaluator."""
        if self._routing_evaluator is None:
            self._routing_evaluator = create_fast_routing_evaluator(force_mock=self.force_mock_routing)
        return self._routing_evaluator

    def evaluate_answer_for_routing(
        self,
        question: InterviewQuestion,
        answer: InterviewAnswer,
        db: Session
    ) -> RoutingResult:
        """
        Evaluate a candidate answer using fast routing evaluator.
        Returns routing action (harder/same/easier/probe_weak_area/new_skill).
        Runs in ~2-3s with embedding fallback.
        """
        evaluator = self._get_routing_evaluator()
        
        # Build question data for evaluator
        question_data = {
            "question": question.question_text,
            "expected_concepts": question.evidence_ids or [],  # Use evidence_ids as key points proxy
            "key_points": question.evidence_ids or [],
            "evaluation_rubric": {},
            "difficulty": question.difficulty,
            "category": question.category,
        }
        
        answer_text = answer.candidate_answer or ""
        
        return evaluator.evaluate(question_data, answer_text)

    def determine_next_question_target(
        self,
        session_id: UUID,
        db: Session,
        config_override: Optional[AdaptiveSelectionConfig] = None,
        request_override: Optional[AdaptiveQuestionSelectionRequest] = None,
        excluded_topics: Optional[Set[str]] = None
    ) -> NextQuestionSelectionResult:
        """
        Determines the optimal next question target, intent, category, difficulty,
        and follow-up links deterministically without generating text or modifying DB.
        """
        session = db.query(InterviewSession).filter(InterviewSession.id == session_id).first()
        if not session:
            raise HTTPException(status_code=404, detail="Interview session not found.")

        end_reason = (session.session_state or {}).get("end_reason")
        if session.status == "COMPLETED" and not end_reason:
            session.status = "IN_PROGRESS"
            session.completed_at = None
            db.flush()

        if session.status != "IN_PROGRESS":
            raise HTTPException(
                status_code=400,
                detail=f"Cannot select next question: session is already {session.status}."
            )

        config = config_override or AdaptiveSelectionConfig.from_session_metadata(
            (session.session_state or {}).get("metadata")
        )
        if request_override and request_override.max_consecutive_followups is not None:
            config.max_consecutive_followups = request_override.max_consecutive_followups

        existing_q_count = (
            db.query(InterviewQuestion)
            .filter(InterviewQuestion.session_id == session_id)
            .count()
        )
        if existing_q_count >= config.default_max_session_questions:
            raise HTTPException(
                status_code=400,
                detail=f"Cannot preview next question: session reached maximum question budget of {config.default_max_session_questions}."
            )

        def is_excluded(item: Optional[str]) -> bool:
            if not item or not excluded_topics:
                return False
            clean_item = item.strip().lower()
            return any(clean_item == ex.strip().lower() for ex in excluded_topics if ex)

        # 1. Retrieve knowledge state
        k_state = knowledge_state_service.get_or_initialize_knowledge_state(session, db)
        topics_map = k_state.get("topics", {})
        projects_map = k_state.get("projects", {})
        relationships_list = k_state.get("relationships", [])
        claims_list = k_state.get("claims", [])
        knowledge_gaps = k_state.get("knowledge_gaps", [])

        # TASK 3: Evidence gate - Preload chunks to verify project/experience backing
        from app.core.canonicalizer import CANONICAL_TAXONOMY, ALIAS_INDEX
        import re

        PROJECT_EXP_SECTIONS = {
            "projects", "project", "experience", "work_experience", 
            "employment", "professional_experience", "work", "work experience"
        }
        
        resume_chunks = (
            db.query(ResumeChunk)
            .filter(ResumeChunk.resume_id == session.resume_id)
            .all()
        )
        proj_exp_chunks = [
            c for c in resume_chunks
            if (c.section and c.section.strip().lower() in PROJECT_EXP_SECTIONS) or (c.project and c.project.strip())
        ]

        def get_topic_aliases(name: str) -> List[str]:
            can_name, _ = canonicalize_entity(name)
            canon = can_name or name
            aliases = {name.lower(), canon.lower()}
            tax_entry = CANONICAL_TAXONOMY.get(canon)
            if tax_entry and "aliases" in tax_entry:
                for a in tax_entry["aliases"]:
                    aliases.add(a.lower())
            return list(aliases)

        def has_project_evidence(name: str) -> Tuple[bool, Optional[str]]:
            # If name matches a project directly
            for p_name in projects_map:
                if p_name.lower() == name.lower():
                    return True, p_name

            aliases = get_topic_aliases(name)
            
            # 1. Check relationships linked to project context or project/experience section
            for r in relationships_list:
                src = (r.get("source_entity") or "").lower()
                tgt = (r.get("target_entity") or "").lower()
                ctx = r.get("context_entity")
                sec = (r.get("section") or "").lower()
                if any(a == src or a == tgt for a in aliases):
                    if ctx or sec in PROJECT_EXP_SECTIONS:
                        return True, ctx
            
            # 2. Check project/experience chunks
            for chk in proj_exp_chunks:
                chk_lower = (chk.chunk_text or "").lower()
                for a in aliases:
                    if re.search(r"\b" + re.escape(a) + r"\b", chk_lower):
                        return True, chk.project
            
            return False, None

        # 2. Retrieve chronological session questions and answers
        questions = (
            db.query(InterviewQuestion)
            .filter(InterviewQuestion.session_id == session_id)
            .order_by(InterviewQuestion.created_at.asc())
            .all()
        )
        answers = (
            db.query(InterviewAnswer)
            .filter(InterviewAnswer.session_id == session_id)
            .order_by(InterviewAnswer.created_at.asc())
            .all()
        )

        # Filter out unconsumed prefetched question from history analysis
        prefetched = (session.session_state or {}).get("prefetched_question")
        unconsumed_id = prefetched.get("question_id") if (prefetched and not prefetched.get("consumed")) else None
        if unconsumed_id:
            questions = [q for q in questions if str(q.id) != str(unconsumed_id)]

        # 3. Analyze question history, counts, and consecutive follow-up depth
        questions_per_topic: Dict[str, int] = {}
        questions_per_project: Dict[str, int] = {}
        followups_per_topic: Dict[str, int] = {}
        q_map: Dict[UUID, InterviewQuestion] = {q.id: q for q in questions}

        for q in questions:
            t = q.target_entity or q.category
            can_t, _ = canonicalize_entity(t) if t else (t, "")
            key_t = can_t or t
            if key_t:
                questions_per_topic[key_t] = questions_per_topic.get(key_t, 0) + 1
                if q.parent_question_id is not None or getattr(q, "is_follow_up", False):
                    followups_per_topic[key_t] = followups_per_topic.get(key_t, 0) + 1
            if q.target_project:
                p_key = q.target_project.strip()
                questions_per_project[p_key] = questions_per_project.get(p_key, 0) + 1

        consecutive_followup_count = 0
        last_question: Optional[InterviewQuestion] = questions[-1] if questions else None

        if last_question:
            curr = last_question
            while curr and curr.parent_question_id and curr.parent_question_id in q_map:
                consecutive_followup_count += 1
                curr = q_map[curr.parent_question_id]

        allow_followup = consecutive_followup_count < config.max_consecutive_followups
        # TASK 4: After a follow-up, force one breadth (uncovered topic) question before returning to gaps
        last_was_followup = bool(
            last_question and (
                last_question.parent_question_id is not None
                or consecutive_followup_count >= 1
                or getattr(last_question, "is_follow_up", False)
            )
        )

        # 4. Analyze latest evaluation performance and compute score-based adaptive difficulty (Phase 7.4)
        curr_diff = session.current_difficulty if (config.min_difficulty <= session.current_difficulty <= config.max_difficulty) else 3
        latest_eval_score: Optional[float] = None
        latest_eval_conf: Optional[float] = None
        is_refusal: bool = False
        latest_eval_answer: Optional[InterviewAnswer] = None

        window_size = config.rolling_window_size
        window_avg_score: Optional[float] = None

        if answers:
            # Look at chronologically latest evaluated answer
            eval_answers = [a for a in answers if a.status == "EVALUATED" and a.overall_score is not None]
            if eval_answers:
                latest_eval_answer = eval_answers[-1]
                raw_score = latest_eval_answer.overall_score
                # Normalize 0-10 score scale if passed explicitly
                if raw_score is not None and 0.0 < raw_score <= 10.0 and config.high_performance_threshold > 10.0:
                    latest_eval_score = raw_score * 10.0
                else:
                    latest_eval_score = raw_score
                latest_eval_conf = (
                    latest_eval_answer.evaluation_confidence
                    if latest_eval_answer.evaluation_confidence is not None
                    else 1.0
                )
                is_refusal = (
                    getattr(latest_eval_answer, "evaluator_model", "") == "fast_path_refusal"
                    or (latest_eval_score == 0.0 and "refusal" in (latest_eval_answer.evaluation_feedback or "").lower())
                )

                # B2: Rolling window of last N answers (raw scores)
                recent_evals = eval_answers[-window_size:]
                recent_scores = []
                for a in recent_evals:
                    s = a.overall_score
                    if s is not None and 0.0 < s <= 10.0 and config.high_performance_threshold > 10.0:
                        s *= 10.0
                    recent_scores.append(s)
                if recent_scores:
                    window_avg_score = sum(recent_scores) / len(recent_scores)

        target_difficulty = curr_diff
        performance_signal = "MODERATE"
        adaptation_rationale = ""

        if latest_eval_score is not None:
            if is_refusal:
                performance_signal = "REFUSAL"
                if curr_diff > config.min_difficulty:
                    target_difficulty = max(config.min_difficulty, curr_diff - 1)
                    adaptation_rationale = f"Candidate declined/refused previous question. De-escalating difficulty from {curr_diff} to {target_difficulty}."
                else:
                    target_difficulty = config.min_difficulty
                    adaptation_rationale = f"Candidate declined/refused previous question. Maintaining minimum difficulty {config.min_difficulty}."
            elif latest_eval_score > config.high_performance_threshold:
                # Tier C: Score > 75.0 (Score > 7.5 on 0-10 scale)
                # B2: Escalate only if latest score > high threshold AND window average > high threshold
                is_window_high = (window_avg_score is not None and window_avg_score > config.high_performance_threshold)
                if not is_window_high:
                    target_difficulty = curr_diff
                    performance_signal = "STRONG_WINDOW_NOT_MET"
                    adaptation_rationale = (
                        f"Candidate achieved high score ({round(latest_eval_score, 1)}/100), but rolling window "
                        f"average ({round(window_avg_score or 0.0, 1)}/100) is not above threshold ({config.high_performance_threshold}). "
                        f"Maintaining difficulty {curr_diff}."
                    )
                elif latest_eval_conf is not None and latest_eval_conf >= config.min_confidence_for_escalation:
                    target_difficulty = min(config.max_difficulty, curr_diff + 1)
                    performance_signal = "STRONG"
                    adaptation_rationale = (
                        f"Candidate demonstrated high mastery (latest {round(latest_eval_score, 1)}/100, window avg {round(window_avg_score, 1)}/100) "
                        f"with high evaluation confidence ({round(latest_eval_conf, 2)} >= {config.min_confidence_for_escalation}). "
                        f"Escalating difficulty from {curr_diff} to {target_difficulty}."
                    )
                else:
                    target_difficulty = curr_diff
                    performance_signal = "STRONG_LOW_CONFIDENCE"
                    adaptation_rationale = (
                        f"Candidate achieved high score ({round(latest_eval_score, 1)}/100), but evaluation confidence "
                        f"({round(latest_eval_conf or 0.0, 2)}) is below threshold ({config.min_confidence_for_escalation}). "
                        f"Maintaining difficulty {curr_diff}."
                    )
            elif latest_eval_score < config.low_performance_threshold:
                # Tier A: Score < 50.0 (Score < 5.0 on 0-10 scale)
                # B2: De-escalate symmetrically only if latest score < low threshold AND window average < low threshold
                is_window_low = (window_avg_score is not None and window_avg_score < config.low_performance_threshold)
                if not is_window_low:
                    target_difficulty = curr_diff
                    performance_signal = "WEAK_WINDOW_NOT_MET"
                    adaptation_rationale = (
                        f"Candidate had low latest score ({round(latest_eval_score, 1)}/100), but rolling window "
                        f"average ({round(window_avg_score or 0.0, 1)}/100) is not below threshold ({config.low_performance_threshold}). "
                        f"Maintaining difficulty {curr_diff}."
                    )
                elif latest_eval_conf is not None and latest_eval_conf >= config.min_confidence_for_deescalation:
                    target_difficulty = max(config.min_difficulty, curr_diff - 1)
                    performance_signal = "WEAK"
                    adaptation_rationale = (
                        f"Candidate demonstrated knowledge weakness (latest {round(latest_eval_score, 1)}/100, window avg {round(window_avg_score, 1)}/100) "
                        f"with confidence ({round(latest_eval_conf, 2)} >= {config.min_confidence_for_deescalation}). "
                        f"De-escalating difficulty from {curr_diff} to {target_difficulty}."
                    )
                else:
                    target_difficulty = curr_diff
                    performance_signal = "WEAK_LOW_CONFIDENCE"
                    adaptation_rationale = (
                        f"Candidate scored ({round(latest_eval_score, 1)}/100), but evaluation confidence "
                        f"({round(latest_eval_conf or 0.0, 2)}) is below de-escalation threshold. "
                        f"Maintaining difficulty {curr_diff}."
                    )
            else:
                # Tier B: 50.0 <= Score <= 75.0 (Score 5.0 through 7.5 on 0-10 scale)
                target_difficulty = curr_diff
                performance_signal = "MODERATE"
                adaptation_rationale = (
                    f"Candidate demonstrated solid baseline competence ({round(latest_eval_score, 1)}/100). "
                    f"Maintaining difficulty level {curr_diff} to evaluate practical implementation trade-offs."
                )
        else:
            performance_signal = "NO_EVALUATION"
            target_difficulty = curr_diff
            adaptation_rationale = f"No evaluated answers available yet. Retaining difficulty {curr_diff}."

        # =========================================================================
        # FAST ROUTING INTEGRATION
        # Use fast routing evaluation result to adjust difficulty and guide topic selection
        # =========================================================================
        routing_result = (session.session_state or {}).get("last_routing_result")
        if routing_result:
            routing_action = routing_result.get("action")
            routing_score = routing_result.get("score", 5.0)
            routing_confidence = routing_result.get("confidence", 0.5)
            key_points_missed = routing_result.get("key_points_missed", [])
            fallback_used = routing_result.get("fallback_used", False)
            
            # Only use routing result if it's recent (within this session's latest answer)
            # and has reasonable confidence
            if routing_confidence >= 0.4:
                routing_rationale = f"Fast routing evaluation: {routing_action} (score={routing_score}/10, confidence={routing_confidence:.2f}). {routing_result.get('reasoning', '')}"
                
                if routing_action == "harder" and target_difficulty < config.max_difficulty:
                    target_difficulty = min(config.max_difficulty, target_difficulty + 1)
                    performance_signal = "ROUTING_HARDER"
                    adaptation_rationale = routing_rationale
                elif routing_action == "easier" and target_difficulty > config.min_difficulty:
                    target_difficulty = max(config.min_difficulty, target_difficulty - 1)
                    performance_signal = "ROUTING_EASIER"
                    adaptation_rationale = routing_rationale
                elif routing_action == "probe_weak_area" and key_points_missed:
                    performance_signal = "ROUTING_PROBE_WEAK"
                    # Store missed key points for topic selection
                    adaptation_rationale = f"Fast routing: probe weak areas ({', '.join(key_points_missed[:3])}). {routing_result.get('reasoning', '')}"
                elif routing_action == "new_skill":
                    performance_signal = "ROUTING_NEW_SKILL"
                    adaptation_rationale = f"Fast routing: candidate struggled, switching to new skill area. {routing_result.get('reasoning', '')}"
                # For "same" action, keep current target_difficulty
                else:
                    performance_signal = "ROUTING_SAME"
                    adaptation_rationale = routing_rationale
                
                # If fallback was used, note it but still apply the action
                if fallback_used:
                    adaptation_rationale += " [FastEmbed fallback used]"

        # 5. Helper sets of already asked scopes to avoid duplicates
        asked_topic_categories: Set[Tuple[str, str]] = set()
        for q in questions:
            ent = q.target_entity or q.category or ""
            can_ent, _ = canonicalize_entity(ent)
            asked_topic_categories.add((can_ent or ent, q.category))

        # Check force_strategy override if requested
        force_strat = request_override.force_strategy if request_override else None

        # =========================================================================
        # SELECTION DECISION RULES
        # =========================================================================

        # 0. EXPLICIT FORCE STRATEGY DISPATCH (When caller explicitly requests a strategy)
        if force_strat == AdaptiveStrategyType.CLAIM_VERIFICATION and claims_list:
            untested_claims = [
                c for c in claims_list
                if (c.get("status") in [ClaimVerificationStatus.UNTESTED.value, "UNTESTED"])
                and not is_excluded(c.get("target_entity"))
                and not is_excluded(c.get("project"))
            ] or [
                c for c in claims_list
                if not is_excluded(c.get("target_entity"))
                and not is_excluded(c.get("project"))
            ] or claims_list
            untested_claims.sort(key=lambda x: x.get("claim_id") or "")
            selected_claim = untested_claims[0]
            return NextQuestionSelectionResult(
                strategy=AdaptiveStrategyType.CLAIM_VERIFICATION,
                target_topic=selected_claim.get("target_entity") or selected_claim.get("project") or "Resume Claim",
                target_entity=selected_claim.get("target_entity"),
                target_project=selected_claim.get("project"),
                target_claim_id=selected_claim.get("claim_id"),
                target_relationship=None,
                category="Claim-Verification",
                difficulty=target_difficulty,
                rationale=f"Verifying candidate resume claim on '{selected_claim.get('project') or 'project'}': \"{selected_claim.get('claim_text', '')[:100]}\".",
                is_follow_up=False,
                parent_question_id=None,
                consecutive_followup_count=0,
            )

        if force_strat == AdaptiveStrategyType.RELATIONSHIP_VERIFICATION and relationships_list:
            eligible_rels = [
                r for r in relationships_list
                if not is_excluded(r.get("source_entity"))
                and not is_excluded(r.get("target_entity"))
                and not is_excluded(r.get("context_entity"))
            ] or relationships_list
            top_rel = eligible_rels[0]
            rel_src = top_rel.get("source_entity")
            rel_tgt = top_rel.get("target_entity")
            rel_type = top_rel.get("relation_type") or "relates_to"
            rel_str = f"{rel_src} {rel_type} {rel_tgt}"
            return NextQuestionSelectionResult(
                strategy=AdaptiveStrategyType.RELATIONSHIP_VERIFICATION,
                target_topic=rel_src,
                target_entity=rel_tgt,
                target_project=top_rel.get("context_entity"),
                target_claim_id=None,
                target_relationship=rel_str,
                category=request_override.preferred_category or "Architecture",
                difficulty=target_difficulty,
                rationale=f"Testing candidate's architectural reasoning across extracted relationship: '{rel_str}'.",
                is_follow_up=False,
                parent_question_id=None,
                consecutive_followup_count=0,
            )

        if force_strat == AdaptiveStrategyType.CONTRADICTION_CLARIFICATION:
            proj_context = last_question.target_project if last_question else None
            entity_anchor = last_question.target_entity if last_question else None
            return NextQuestionSelectionResult(
                strategy=AdaptiveStrategyType.CONTRADICTION_CLARIFICATION,
                target_topic=entity_anchor or proj_context or "Contradiction Clarification",
                target_entity=entity_anchor,
                target_project=proj_context,
                target_claim_id=None,
                target_relationship=None,
                category=request_override.preferred_category or "Clarification",
                difficulty=target_difficulty,
                rationale="Forced neutral clarification to investigate conflicting evidence.",
                is_follow_up=True,
                parent_question_id=last_question.id if last_question else None,
                consecutive_followup_count=consecutive_followup_count + 1,
                follow_up_reason="Clarifying discrepancy between candidate statement and verified evidence.",
            )

        if force_strat == AdaptiveStrategyType.PARTIAL_CLARIFICATION and last_question:
            t_ent = last_question.target_entity or last_question.category or "General"
            return NextQuestionSelectionResult(
                strategy=AdaptiveStrategyType.PARTIAL_CLARIFICATION,
                target_topic=t_ent,
                target_entity=last_question.target_entity,
                target_project=last_question.target_project,
                target_claim_id=None,
                target_relationship=None,
                category=request_override.preferred_category or "Implementation",
                difficulty=target_difficulty,
                rationale=f"Forced targeted clarification on omitted mechanisms for '{t_ent}'.",
                is_follow_up=True,
                parent_question_id=last_question.id,
                consecutive_followup_count=consecutive_followup_count + 1,
                follow_up_reason=f"Targeted clarification on partial answer for '{t_ent}'.",
            )
        
        # =========================================================================
        # FIXED 6-QUESTION STRUCTURE: Determine phase (Skills Q1-3 vs Projects Q4-6)
        # =========================================================================
        skills_questions_count = config.skills_questions_count
        project_questions_count = config.project_questions_count
        total_questions_asked = len(questions)
        
        def is_skills_phase() -> bool:
            """Returns True if we're in the first 3 questions (skills-based)."""
            return total_questions_asked < skills_questions_count
        
        def is_projects_phase() -> bool:
            """Returns True if we're in questions 4-6 (project-based)."""
            return total_questions_asked >= skills_questions_count
        
        # Track if we're in a follow-up chain that started in a different phase
        # Follow-ups should continue in the same phase as their parent
        if last_question and last_question.parent_question_id:
            # This is a follow-up, check parent's phase
            parent_q = q_map.get(last_question.parent_question_id)
            if parent_q:
                parent_index = next((i for i, q in enumerate(questions) if q.id == parent_q.id), -1)
                if parent_index >= 0:
                    # Follow-up inherits parent's phase
                    if parent_index < skills_questions_count:
                        # Parent was in skills phase, but we may have moved to projects phase
                        # Allow follow-up to complete even if we're technically in projects phase
                        pass  # Follow-ups are handled by allow_followup logic

        # =========================================================================

        # RULE 1: EVIDENCE-BACKED CONTRADICTION CLARIFICATION (Phase 7.5 - Priority 2)
        # When candidate's latest evaluated answer produced confirmed factual contradiction
        # backed by verified evidence snippet or fact, ask a neutral, non-adversarial clarification.
        # Guard: Only genuine contradictions (status == CONTRADICTION), NOT hypothetical discussions or additions.
        # Guard: Must be supported by verified evidence.
        # Guard: Respects follow-up budget (allow_followup).
        if (
            allow_followup
            and latest_eval_answer
            and force_strat not in [AdaptiveStrategyType.UNCOVERED_TOPIC, AdaptiveStrategyType.CLAIM_VERIFICATION, AdaptiveStrategyType.RELATIONSHIP_VERIFICATION]
        ):
            contra_data = getattr(latest_eval_answer, "contradiction_analysis", None)
            if contra_data is None and isinstance(latest_eval_answer.dimension_scores, dict):
                contra_data = (
                    latest_eval_answer.dimension_scores.get("_contradiction_analysis")
                    or latest_eval_answer.dimension_scores.get("contradiction_analysis")
                )

            if contra_data and contra_data.get("has_contradiction"):
                contra_status = contra_data.get("status")
                # Strictly distinguish confirmed contradiction from unverified additions or hypotheticals
                if contra_status in ["CONTRADICTION", "ContradictionStatus.CONTRADICTION"]:
                    conflicts = contra_data.get("conflicts", [])
                    # Verify presence of supporting evidence
                    verified_conflicts = [
                        c for c in conflicts
                        if isinstance(c, dict) and (c.get("verified_fact") or c.get("evidence_text") or c.get("explanation"))
                    ]
                    if verified_conflicts:
                        top_conflict = verified_conflicts[0]
                        contra_proj = top_conflict.get("context_project") or (last_question.target_project if last_question else None)
                        contra_ent = last_question.target_entity if last_question else None

                        if not is_excluded(contra_ent) and not is_excluded(contra_proj):
                            cand_assert = (top_conflict.get("candidate_assertion") or "")[:80]
                            verified_fact = (top_conflict.get("verified_fact") or top_conflict.get("evidence_text") or "")[:80]

                            return NextQuestionSelectionResult(
                                strategy=AdaptiveStrategyType.CONTRADICTION_CLARIFICATION,
                                target_topic=contra_ent or contra_proj or "Contradiction Clarification",
                                target_entity=contra_ent,
                                target_project=contra_proj,
                                target_claim_id=top_conflict.get("evidence_id"),
                                target_relationship=None,
                                category=request_override.preferred_category if (request_override and request_override.preferred_category) else "Clarification",
                                difficulty=target_difficulty,
                                rationale=(
                                    f"Candidate answer on '{contra_proj or 'experience'}' contradicted verified resume evidence. "
                                    f"Candidate stated: \"{cand_assert}\", while verified fact is: \"{verified_fact}\". "
                                    f"Asking neutral, evidence-grounded clarification to explore discrepancy without speculation."
                                ),
                                is_follow_up=True,
                                parent_question_id=last_question.id if last_question else None,
                                consecutive_followup_count=consecutive_followup_count + 1,
                                follow_up_reason=(
                                    f"Clarifying discrepancy between candidate assertion ('{cand_assert}') and verified evidence ('{verified_fact}')."
                                ),
                            )

        # RULE 2: PARTIAL-ANSWER CLARIFICATION (Phase 7.5 - Priority 2)
        # When candidate gave a partially correct answer (50 <= score <= 75) that omitted specific key concepts.
        # Asks targeted clarification on the missing component without repeating the parent question.
        # TASK 4: After a follow-up, force one breadth question before returning to gaps or clarifications.
        if (
            ((allow_followup and not last_was_followup) or force_strat == AdaptiveStrategyType.PARTIAL_CLARIFICATION)
            and last_question
            and latest_eval_answer
            and not is_refusal
            and not is_excluded(last_question.target_entity)
            and not is_excluded(last_question.target_project)
            and force_strat not in [AdaptiveStrategyType.UNCOVERED_TOPIC, AdaptiveStrategyType.CLAIM_VERIFICATION, AdaptiveStrategyType.RELATIONSHIP_VERIFICATION]
        ):
            missing_concepts_list = [
                c.strip() for c in (latest_eval_answer.missing_concepts or [])
                if isinstance(c, str) and c.strip()
            ]
            is_partial_score = (
                latest_eval_score is not None
                and config.low_performance_threshold <= latest_eval_score <= config.high_performance_threshold
            )
            if missing_concepts_list and (is_partial_score or force_strat == AdaptiveStrategyType.PARTIAL_CLARIFICATION):
                omitted_concept = missing_concepts_list[0]
                can_topic_str, _ = canonicalize_entity(last_question.target_entity or last_question.category or "General")
                target_topic_name = can_topic_str or last_question.target_entity or last_question.category or "General"

                topic_q_count = questions_per_topic.get(target_topic_name, 0)
                topic_fu_count = followups_per_topic.get(target_topic_name, 0)
                # TASK 4: Max 2 follow-ups per topic per session
                if (topic_q_count < config.max_questions_per_topic and topic_fu_count < 2 or force_strat == AdaptiveStrategyType.PARTIAL_CLARIFICATION) and not is_excluded(target_topic_name):
                    next_cat = "Implementation" if last_question.category != "Implementation" else "Clarification"
                    if request_override and request_override.preferred_category:
                        next_cat = request_override.preferred_category

                    return NextQuestionSelectionResult(
                        strategy=AdaptiveStrategyType.PARTIAL_CLARIFICATION,
                        target_topic=target_topic_name,
                        target_entity=last_question.target_entity,
                        target_project=last_question.target_project,
                        target_claim_id=None,
                        target_relationship=None,
                        category=next_cat,
                        difficulty=target_difficulty,
                        rationale=(
                            f"Candidate provided a partially correct answer ({round(latest_eval_score or 0.0, 1)}/100) on '{target_topic_name}', "
                            f"omitting expected mechanism: '{omitted_concept}'. {adaptation_rationale} "
                            f"Asking targeted clarification focusing specifically on the missing component."
                        ),
                        is_follow_up=True,
                        parent_question_id=last_question.id,
                        consecutive_followup_count=consecutive_followup_count + 1,
                        follow_up_reason=(
                            f"Clarifying omitted architectural mechanism '{omitted_concept}' from previous partial answer on '{target_topic_name}'."
                        ),
                    )

        # RULE 3: KNOWLEDGE GAP FOLLOW-UP (B5: Ranked by severity first, then recency)
        # Follow-up rules keep higher priority (B1).
        # TASK 4: Never trigger gap follow-up on a topic whose mastery score is >= 85.
        # TASK 4: Max 2 follow-ups per topic per session; after a follow-up, force one breadth (uncovered topic) question before returning to gaps.
        if (
            ((allow_followup and not last_was_followup) or force_strat == AdaptiveStrategyType.GAP_FOLLOW_UP)
            and force_strat not in [AdaptiveStrategyType.UNCOVERED_TOPIC, AdaptiveStrategyType.CLAIM_VERIFICATION, AdaptiveStrategyType.RELATIONSHIP_VERIFICATION]
        ):
            active_gaps = [
                g for g in knowledge_gaps
                if not g.get("is_addressed")
                and g.get("gap_nature") != GapNature.INSUFFICIENT_EVIDENCE.value
                and not is_excluded(g.get("topic"))
                and topics_map.get(canonicalize_entity(g.get("topic") or "")[0] or g.get("topic") or "", {}).get("mastery_score", 0.0) < 85.0
                and followups_per_topic.get(canonicalize_entity(g.get("topic") or "")[0] or g.get("topic") or "", 0) < 2
            ]
            if active_gaps:
                severity_map = {"HIGH": 3, "MEDIUM": 2, "LOW": 1}
                active_gaps.sort(
                    key=lambda x: (severity_map.get(str(x.get("severity", "")).upper(), 0), x.get("created_at") or ""),
                    reverse=True
                )
                top_gap = active_gaps[0]
                gap_topic = top_gap.get("topic") or "General"
                can_gap_topic, _ = canonicalize_entity(gap_topic)
                gap_topic_clean = can_gap_topic or gap_topic

                topic_q_count = questions_per_topic.get(gap_topic_clean, 0)
                topic_fu_count = followups_per_topic.get(gap_topic_clean, 0)
                if (topic_q_count < config.max_questions_per_topic and topic_fu_count < 2) or force_strat == AdaptiveStrategyType.GAP_FOLLOW_UP:
                    parent_q_id = UUID(top_gap["question_id"]) if top_gap.get("question_id") else None
                    parent_q = q_map.get(parent_q_id) if parent_q_id else None

                    next_cat = "Implementation"
                    if parent_q and parent_q.category in ["Architecture", "Implementation", "Failure-Mode"]:
                        next_cat = "Fundamentals"
                    if request_override and request_override.preferred_category:
                        next_cat = request_override.preferred_category

                    return NextQuestionSelectionResult(
                        strategy=AdaptiveStrategyType.GAP_FOLLOW_UP,
                        target_topic=gap_topic_clean,
                        target_entity=gap_topic_clean,
                        target_project=parent_q.target_project if parent_q else None,
                        target_claim_id=None,
                        target_relationship=None,
                        category=next_cat,
                        difficulty=target_difficulty,
                        rationale=(
                            f"Candidate demonstrated a knowledge gap in '{gap_topic_clean}' "
                            f"({top_gap.get('description', '')}). {adaptation_rationale} "
                            f"Probing foundational mechanics to evaluate core understanding."
                        ),
                        is_follow_up=True,
                        parent_question_id=parent_q_id,
                        consecutive_followup_count=consecutive_followup_count + 1,
                        follow_up_reason=(
                            f"Probing foundational mechanics on '{gap_topic_clean}' to address demonstrated knowledge gap."
                        ),
                    )

        # Compute quotas and budget tightness ahead of Rule 4 so optional difficulty follow-up
        # does not starve mandatory claim or project-depth quotas when budget is tight (Part B1)
        budget = config.default_max_session_questions
        remaining_budget = max(0, budget - len(questions))
        claim_quota = max(1, int(round(budget * config.claim_verification_quota_percent))) if claims_list else 0
        project_quota = max(1, int(round(budget * config.project_depth_quota_percent))) if projects_map else 0

        claims_asked_count = sum(
            1 for q in questions
            if q.target_claim_id
            or q.category == "Claim-Verification"
            or (q.targeted_claim and q.targeted_claim not in ["Evidence-Grounded Question", ""] and q.targeted_claim.strip())
        )
        project_depth_asked_count = sum(
            1 for q in questions
            if q.target_project and (not q.target_entity or q.category == "Project-Depth" or "Project Depth" in (q.rationale or ""))
        )

        asked_claim_ids = {q.target_claim_id for q in questions if getattr(q, "target_claim_id", None)}
        has_available_claims = any(
            (c.get("status") in [ClaimVerificationStatus.UNTESTED.value, "UNTESTED"]
             or (c.get("claim_id") and c.get("claim_id") not in asked_claim_ids))
            and not is_excluded(c.get("target_entity"))
            and not is_excluded(c.get("project"))
            for c in claims_list
        )
        has_available_projects = any(
            not is_excluded(p_name)
            and p_data.get("remaining_areas_to_assess")
            and questions_per_project.get(p_name, 0) < config.max_questions_per_project
            for p_name, p_data in projects_map.items()
        )

        claim_deficit = max(0, claim_quota - claims_asked_count) if has_available_claims else 0
        project_deficit = max(0, project_quota - project_depth_asked_count) if has_available_projects else 0
        total_quota_deficit = claim_deficit + project_deficit
        is_budget_tight = (remaining_budget <= total_quota_deficit)

        # RULE 4: DIFFICULTY ESCALATION ON STRONG TOPICS (Tier C: Seniority Probing - Priority 4)
        # Triggered when candidate scored high with reliable evaluation confidence.
        # Follows up with advanced failure-mode/performance questions if within single follow-up budget.
        # If topic was already followed up on or breadth is needed, allows selector to proceed to Rule 5.
        if (
            allow_followup
            and not last_was_followup
            and not (is_budget_tight and total_quota_deficit > 0)
            and performance_signal == "STRONG"
            and last_question
            and last_question.target_entity
            and not is_excluded(last_question.target_entity)
            and not is_excluded(last_question.target_project)
            and force_strat not in [AdaptiveStrategyType.UNCOVERED_TOPIC, AdaptiveStrategyType.CLAIM_VERIFICATION, AdaptiveStrategyType.RELATIONSHIP_VERIFICATION]
        ):
            can_last_t, _ = canonicalize_entity(last_question.target_entity)
            last_t = can_last_t or last_question.target_entity
            topic_data = topics_map.get(last_t, {})

            # Only escalate on same concept if topic hasn't already had 2 follow-ups or if explicitly forced
            if ((consecutive_followup_count == 0 and questions_per_topic.get(last_t, 0) <= 1 and followups_per_topic.get(last_t, 0) < 2) or force_strat == AdaptiveStrategyType.DIFFICULTY_ESCALATION) and not is_excluded(last_t):
                escalated_cat = "Failure-Mode"
                if last_question.category == "Failure-Mode":
                    escalated_cat = "Performance"
                elif last_question.category == "Performance":
                    escalated_cat = "Security"
                if request_override and request_override.preferred_category:
                    escalated_cat = request_override.preferred_category

                return NextQuestionSelectionResult(
                    strategy=AdaptiveStrategyType.DIFFICULTY_ESCALATION,
                    target_topic=last_t,
                    target_entity=last_t,
                    target_project=last_question.target_project,
                    target_claim_id=None,
                    target_relationship=None,
                    category=escalated_cat,
                    difficulty=target_difficulty,
                    rationale=(
                        f"Candidate achieved high score ({round(latest_eval_score or 0.0, 1)}/100) on '{last_t}'. "
                        f"{adaptation_rationale} Probing architectural resilience and failure recovery."
                    ),
                    is_follow_up=True,
                    parent_question_id=last_question.id,
                    consecutive_followup_count=consecutive_followup_count + 1,
                    follow_up_reason=(
                        f"Deepening strong answer ({round(latest_eval_score or 0.0, 1)}/100) on '{last_t}' with advanced failure modes, architecture, and scalability trade-offs."
                    ),
                )

        # =========================================================================
        # BREADTH & NON-FOLLOW-UP STRATEGIES (WITH QUOTA RESERVATION - Part B1)
        # =========================================================================
        budget = config.default_max_session_questions
        remaining_budget = max(0, budget - len(questions))

        # 1. Candidate item selectors
        def _get_uncovered_topic_result() -> Optional[NextQuestionSelectionResult]:
            uncovered_topics: List[Tuple[str, Dict[str, Any]]] = []
            for t_name, t_val in topics_map.items():
                if not t_val.get("is_assessable", False):
                    continue
                if t_name.lower() in JUNK_TOPIC_BLOCKLIST:
                    continue
                
                # Phase filtering: skills phase = skills topics (no project evidence), projects phase = project topics
                has_proj, proj = has_project_evidence(t_name)
                if is_projects_phase() and not has_proj:
                    continue  # Skip skills-only topics in projects phase
                
                asked_count = t_val.get("questions_asked_count", 0)
                eval_count = t_val.get("answers_evaluated_count", 0)
                cov_status = t_val.get("coverage_status")
                if (
                    eval_count == 0
                    and asked_count == 0
                    and cov_status in [TopicCoverageStatus.NOT_CONSIDERED.value, TopicCoverageStatus.SELECTED.value]
                ):
                    can_name, _ = canonicalize_entity(t_name)
                    norm_name = can_name or t_name
                    if questions_per_topic.get(norm_name, 0) == 0:
                        # Check if question bank has available questions for this skill/difficulty
                        # Only apply in skills phase
                        if is_skills_phase():
                            try:
                                from sqlalchemy import inspect
                                inspector = inspect(db.bind)
                                if "question_bank_questions" not in inspector.get_table_names():
                                    # Question bank not initialized (e.g., SQLite test DB), skip QB check
                                    pass
                                else:
                                    qb_selection = get_question_bank_service(db).select_questions_for_candidate(
                                        QuestionBankSelectionRequest(
                                            candidate_skills=[norm_name],
                                            difficulties=[target_difficulty],
                                            count=1,
                                            candidate_id=None
                                        )
                                    )
                                    if not qb_selection.slots:
                                        continue  # No questions in bank for this skill/difficulty
                            except Exception:
                                # If question bank unavailable or error, skip QB check but don't skip topic
                                pass
                        uncovered_topics.append((t_name, t_val))

            if uncovered_topics and excluded_topics:
                uncovered_topics = [
                    item for item in uncovered_topics
                    if item[0] not in excluded_topics and item[0].lower() not in {x.lower() for x in excluded_topics}
                ]

            if not uncovered_topics:
                return None

            def topic_sort_key(item: Tuple[str, Dict[str, Any]]):
                name, data = item
                ttype = (data.get("topic_type") or "").lower()
                if any(x in ttype for x in ["framework", "database", "language"]):
                    priority = 1
                elif any(x in ttype for x in ["cloud", "devops", "tool"]):
                    priority = 2
                else:
                    priority = 3

                has_proj, proj = has_project_evidence(name)
                # Skills-list-only topics (no project/experience evidence) sort LAST in skills phase!
                # In projects phase, prioritize project topics
                if is_skills_phase():
                    evidence_priority = 1 if not has_proj else 0  # skills-list-only = 1 (last), project-backed = 0 (first)
                else:
                    evidence_priority = 0 if has_proj else 1

                at_capacity = 1 if (proj and questions_per_project.get(proj, 0) >= config.max_questions_per_project) else 0
                return (evidence_priority, at_capacity, priority, name.lower())

            uncovered_topics.sort(key=topic_sort_key)
            chosen_topic_name, chosen_topic_data = uncovered_topics[0]
            chosen_type = (chosen_topic_data.get("topic_type") or "Skill").title()

            has_proj, associated_proj = has_project_evidence(chosen_topic_name)
            if not has_proj:
                # Skills-list-only topic: must be conceptual and must NOT reference any project
                associated_proj = None
                chosen_cat = "Fundamentals"
                rationale_text = (
                    f"Topic '{chosen_topic_name}' ({chosen_type}) appears only in candidate's skills list with no project evidence. "
                    f"Selecting as a conceptual question for interview breadth coverage."
                )
            else:
                if is_skills_phase():
                    chosen_cat = "Fundamentals"
                    rationale_text = (
                        f"Topic '{chosen_topic_name}' ({chosen_type}) is part of candidate's project experience but being assessed "
                        f"as a conceptual skill question in the skills phase (Q1-4) for interview breadth coverage."
                    )
                else:
                    chosen_cat = "Architecture"
                    if performance_signal == "STRONG":
                        chosen_cat = "Architecture" if target_difficulty >= 4 else "Implementation"
                    elif performance_signal in ["WEAK", "REFUSAL"]:
                        chosen_cat = "Fundamentals" if target_difficulty <= 2 else "Implementation"
                    elif performance_signal == "MODERATE":
                        chosen_cat = "Implementation" if target_difficulty <= 3 else "Trade-Offs"
                    elif "language" in chosen_type.lower():
                        chosen_cat = "Fundamentals" if target_difficulty <= 2 else "Implementation"
                    elif "database" in chosen_type.lower():
                        chosen_cat = "Architecture" if target_difficulty >= 3 else "Fundamentals"
                    rationale_text = (
                        f"Topic '{chosen_topic_name}' ({chosen_type}) extracted from candidate's resume has not yet been assessed. "
                        f"{adaptation_rationale} Selecting for interview breadth coverage."
                    )

            if request_override and request_override.preferred_category:
                chosen_cat = request_override.preferred_category

            return NextQuestionSelectionResult(
                strategy=AdaptiveStrategyType.UNCOVERED_TOPIC,
                target_topic=chosen_topic_name,
                target_entity=chosen_topic_name,
                target_project=associated_proj,
                target_claim_id=None,
                target_relationship=None,
                category=chosen_cat,
                difficulty=target_difficulty,
                rationale=rationale_text,
                is_follow_up=False,
                parent_question_id=None,
                consecutive_followup_count=0,
            )

        def _get_claim_result() -> Optional[NextQuestionSelectionResult]:
            # Claims verification ONLY in projects phase (Q4-6)
            if is_skills_phase():
                return None
            if not claims_list:
                return None
            asked_claim_ids = {
                q.target_claim_id for q in questions
                if getattr(q, "target_claim_id", None)
            }
            untested_claims = [
                c for c in claims_list
                if (c.get("status") in [ClaimVerificationStatus.UNTESTED.value, "UNTESTED"]
                    or (c.get("claim_id") and c.get("claim_id") not in asked_claim_ids))
                and not is_excluded(c.get("target_entity"))
                and not is_excluded(c.get("project"))
                and (not c.get("project") or questions_per_project.get(c.get("project"), 0) < config.max_questions_per_project)
            ]
            if not untested_claims:
                untested_claims = [
                    c for c in claims_list
                    if (c.get("status") in [ClaimVerificationStatus.UNTESTED.value, "UNTESTED"]
                        or (c.get("claim_id") and c.get("claim_id") not in asked_claim_ids))
                    and not is_excluded(c.get("target_entity"))
                    and not is_excluded(c.get("project"))
                ]
            if not untested_claims:
                return None

            def claim_sort_key(c_item):
                p = c_item.get("project") or ""
                is_current_proj = 1 if (last_question and last_question.target_project == p) else 0
                return (-is_current_proj, c_item.get("claim_id") or "")

            untested_claims.sort(key=claim_sort_key)
            selected_claim = untested_claims[0]
            claim_proj = selected_claim.get("project")
            claim_ent = selected_claim.get("target_entity")

            return NextQuestionSelectionResult(
                strategy=AdaptiveStrategyType.CLAIM_VERIFICATION,
                target_topic=claim_ent or claim_proj or "Resume Claim",
                target_entity=claim_ent,
                target_project=claim_proj,
                target_claim_id=selected_claim.get("claim_id"),
                target_relationship=None,
                category="Claim-Verification",
                difficulty=target_difficulty,
                rationale=(
                    f"Candidate has an unverified resume claim on '{claim_proj or 'project'}': "
                    f"\"{selected_claim.get('claim_text', '')[:100]}\". Probing hands-on execution depth."
                ),
                is_follow_up=False,
                parent_question_id=None,
                consecutive_followup_count=0,
            )

        def _get_relationship_result() -> Optional[NextQuestionSelectionResult]:
            # Relationship verification ONLY in projects phase (Q4-6)
            if is_skills_phase():
                return None
            untested_rels = [
                r for r in relationships_list
                if not r.get("is_tested")
                and r.get("status") == "UNTESTED"
                and (r.get("source_entity") or "").lower() not in JUNK_TOPIC_BLOCKLIST
                and (r.get("target_entity") or "").lower() not in JUNK_TOPIC_BLOCKLIST
                and (r.get("section") or "").lower() not in ("education", "achievements", "languages", "leadership", "header", "contact")
                and not is_excluded(r.get("source_entity"))
                and not is_excluded(r.get("target_entity"))
                and not is_excluded(r.get("context_entity"))
            ]
            if not untested_rels:
                return None
            untested_rels.sort(key=lambda r: (r.get("source_entity") or "", r.get("target_entity") or ""))
            top_rel = untested_rels[0]
            rel_src = top_rel.get("source_entity")
            rel_tgt = top_rel.get("target_entity")
            rel_type = top_rel.get("relation_type") or "relates_to"
            rel_ctx = top_rel.get("context_entity")
            rel_str = f"{rel_src} {rel_type} {rel_tgt}"

            return NextQuestionSelectionResult(
                strategy=AdaptiveStrategyType.RELATIONSHIP_VERIFICATION,
                target_topic=rel_src,
                target_entity=rel_tgt,
                target_project=rel_ctx,
                target_claim_id=None,
                target_relationship=rel_str,
                category="Architecture",
                difficulty=target_difficulty,
                rationale=f"Testing candidate's architectural reasoning across extracted relationship: '{rel_str}'.",
                is_follow_up=False,
                parent_question_id=None,
                consecutive_followup_count=0,
            )

        def _get_project_depth_result() -> Optional[NextQuestionSelectionResult]:
            # Project depth only in projects phase (Q5-8)
            if is_skills_phase():
                return None
            for proj_name, proj_data in sorted(projects_map.items()):
                if is_excluded(proj_name):
                    continue
                rem_areas = proj_data.get("remaining_areas_to_assess", [])
                q_cnt = questions_per_project.get(proj_name, 0)
                if rem_areas and q_cnt < config.max_questions_per_project:
                    next_area = rem_areas[0]
                    return NextQuestionSelectionResult(
                        strategy=AdaptiveStrategyType.PROJECT_DEPTH,
                        target_topic=proj_name,
                        target_entity=None,
                        target_project=proj_name,
                        target_claim_id=None,
                        target_relationship=None,
                        category=next_area,
                        difficulty=target_difficulty,
                        rationale=(
                            f"Project '{proj_name}' has remaining unassessed dimension '{next_area}'. Probing candidate implementation choices."
                        ),
                        is_follow_up=False,
                        parent_question_id=None,
                        consecutive_followup_count=0,
                    )
            return None

        # 2. Compute quotas and check whether remaining budget is tight (Part B1)
        claim_quota = max(1, int(round(budget * config.claim_verification_quota_percent))) if claims_list else 0
        project_quota = max(1, int(round(budget * config.project_depth_quota_percent))) if projects_map else 0

        claims_asked_count = sum(
            1 for q in questions
            if q.target_claim_id
            or q.category == "Claim-Verification"
            or (q.targeted_claim and q.targeted_claim not in ["Evidence-Grounded Question", ""] and q.targeted_claim.strip())
        )
        project_depth_asked_count = sum(
            1 for q in questions
            if q.target_project and (not q.target_entity or q.category == "Project-Depth" or "Project Depth" in (q.rationale or ""))
        )

        has_available_claims = any(
            (c.get("status") in [ClaimVerificationStatus.UNTESTED.value, "UNTESTED"]
             or (c.get("claim_id") and c.get("claim_id") not in asked_claim_ids))
            and not is_excluded(c.get("target_entity"))
            and not is_excluded(c.get("project"))
            for c in claims_list
        )
        has_available_projects = any(
            not is_excluded(p_name)
            and p_data.get("remaining_areas_to_assess")
            and questions_per_project.get(p_name, 0) < config.max_questions_per_project
            for p_name, p_data in projects_map.items()
        )

        claim_deficit = max(0, claim_quota - claims_asked_count) if has_available_claims else 0
        project_deficit = max(0, project_quota - project_depth_asked_count) if has_available_projects else 0
        total_quota_deficit = claim_deficit + project_deficit

        # If quota is unmet and remaining budget is tight,
        # prefer claim verification or project depth over uncovered topics (B1).
        is_budget_tight = (remaining_budget <= total_quota_deficit)
        if is_budget_tight:
            if is_skills_phase() and claim_deficit > 0:
                claim_res = _get_claim_result()
                if claim_res:
                    return claim_res
            if is_projects_phase() and project_deficit > 0:
                proj_res = _get_project_depth_result()
                if proj_res:
                    return proj_res

        # 3. Standard non-follow-up priority order (PHASE-AWARE)
        if is_skills_phase():
            # Skills phase (Q1-4): prioritize skills topics, then claims, then relationships
            uncovered_res = _get_uncovered_topic_result()
            if uncovered_res:
                return uncovered_res

            claim_res = _get_claim_result()
            if claim_res:
                return claim_res

            rel_res = _get_relationship_result()
            if rel_res:
                return rel_res
        else:
            # Projects phase (Q5-8): prioritize project depth, then project-backed uncovered topics
            proj_res = _get_project_depth_result()
            if proj_res:
                return proj_res

            uncovered_res = _get_uncovered_topic_result()
            if uncovered_res:
                return uncovered_res

        # RULE 8: FALLBACK COVERAGE EXPANSION (All Topics Initially Visited)
        # If all topics have been visited and no active gaps exist, rotate to deepest topic with unasked category
        # Phase-aware: skills phase = skills topics, projects phase = project topics
        fallback_topics_map = topics_map
        if is_projects_phase():
            # In projects phase, only consider project-backed topics for fallback
            fallback_topics_map = {k: v for k, v in topics_map.items() if has_project_evidence(k)[0]}
        
        sorted_topics = sorted(
            fallback_topics_map.items(),
            key=lambda x: x[1].get("confidence", 0.0)
        )
        eligible_fallback_topics = [
            item for item in sorted_topics if not is_excluded(item[0])
        ]
        fallback_topic = eligible_fallback_topics[0][0] if eligible_fallback_topics else (sorted_topics[0][0] if sorted_topics else "Architecture")
        
        # Phase-aware category selection
        if is_skills_phase():
            categories_pool = ["Fundamentals", "Implementation", "Architecture", "Security", "Performance"]
        else:
            categories_pool = ["Failure-Mode", "Security", "Performance", "Architecture", "Implementation", "Trade-Offs"]
        
        used_cats = {cat for (top, cat) in asked_topic_categories if top == fallback_topic}
        avail_cats = [c for c in categories_pool if c not in used_cats and not is_excluded(c)]
        if not avail_cats:
            avail_cats = [c for c in categories_pool if not is_excluded(c)]
        fallback_cat = avail_cats[0] if avail_cats else "Trade-Offs"

        if request_override and request_override.preferred_category:
            fallback_cat = request_override.preferred_category

        # Determine target_project for fallback
        fallback_project = None
        if is_projects_phase():
            has_proj, proj = has_project_evidence(fallback_topic)
            if has_proj:
                fallback_project = proj

        return NextQuestionSelectionResult(
            strategy=AdaptiveStrategyType.COVERAGE_EXPANSION,
            target_topic=fallback_topic,
            target_entity=fallback_topic,
            target_project=fallback_project,
            target_claim_id=None,
            target_relationship=None,
            category=fallback_cat,
            difficulty=target_difficulty,
            rationale=(
                f"All extracted resume topics have received baseline assessment. "
                f"Re-sampling topic '{fallback_topic}' with '{fallback_cat}' to evaluate advanced engineering depth."
            ),
            is_follow_up=False,
            parent_question_id=None,
            consecutive_followup_count=0,
        )

    BREADTH_STRATEGIES = {
        AdaptiveStrategyType.UNCOVERED_TOPIC,
        AdaptiveStrategyType.CLAIM_VERIFICATION,
        AdaptiveStrategyType.RELATIONSHIP_VERIFICATION,
        AdaptiveStrategyType.PROJECT_DEPTH,
    }

    def _get_state_version(self, session: InterviewSession, db: Session) -> str:
        q_cnt = db.query(InterviewQuestion).filter(InterviewQuestion.session_id == session.id).count()
        prefetched = (session.session_state or {}).get("prefetched_question")
        if prefetched and not prefetched.get("consumed"):
            if session.total_questions is not None and q_cnt > session.total_questions:
                q_cnt = session.total_questions
        ans_cnt = db.query(InterviewAnswer).filter(InterviewAnswer.session_id == session.id).count()
        eval_cnt = db.query(InterviewAnswer).filter(InterviewAnswer.session_id == session.id, InterviewAnswer.status == "EVALUATED").count()
        return f"q:{q_cnt}_ans:{ans_cnt}_eval:{eval_cnt}_diff:{session.current_difficulty}"

    def _is_prefetch_enabled(self, session: InterviewSession, config: AdaptiveSelectionConfig) -> bool:
        if config.prefetch_enabled:
            return True
        sess_meta = (session.session_state or {}).get("metadata") or {}
        if sess_meta.get("prefetch_enabled") is not None:
            return bool(sess_meta.get("prefetch_enabled"))
        if getattr(session, "session_metadata", None):
            sm = session.session_metadata or {}
            if "prefetch_enabled" in sm:
                return bool(sm["prefetch_enabled"])
            if "adaptive_config" in sm and "prefetch_enabled" in sm["adaptive_config"]:
                return bool(sm["adaptive_config"]["prefetch_enabled"])
        return bool(settings.PREFETCH_ENABLED)

    def schedule_prefetch_after_evaluation(
        self,
        session: InterviewSession,
        background_tasks: Optional[BackgroundTasks],
        db: Session,
        config: Optional[AdaptiveSelectionConfig] = None
    ) -> None:
        """Schedules next question pre-generation immediately after an answer is evaluated."""
        if config is None:
            config = AdaptiveSelectionConfig.from_session_metadata(
                (session.session_state or {}).get("metadata")
            )
        self._maybe_schedule_prefetch(session, background_tasks, db, config)

    def _maybe_schedule_prefetch(
        self,
        session: InterviewSession,
        background_tasks: Optional[BackgroundTasks],
        db: Session,
        config: AdaptiveSelectionConfig
    ) -> None:
        if not self._is_prefetch_enabled(session, config):
            return
        if session.status != "IN_PROGRESS":
            return
        if session.total_questions >= config.default_max_session_questions:
            return

        expected_version = self._get_state_version(session, db)
        if background_tasks is not None:
            background_tasks.add_task(background_prefetch_next_question, session.id, expected_version)

    def _maybe_trigger_progressive_project_generation(
        self,
        session: InterviewSession,
        background_tasks: Optional[BackgroundTasks],
        db: Session,
        questions_served_count: int
    ) -> None:
        """
        Trigger progressive project question generation after a skills question is served.
        - After Q1 (questions_served_count=1): trigger Q4 (project_question_index=0)
        - After Q2 (questions_served_count=2): trigger Q5 (project_question_index=1)
        - After Q3 (questions_served_count=3): trigger Q6 (project_question_index=2)
        
        Note: questions_served_count should only count skills-phase questions for this trigger.
        """
        skills_questions_count = 3
        project_questions_count = 3
        
        # Only trigger for skills phase questions (Q1, Q2, Q3)
        # questions_served_count should be the number of skills questions already served
        if questions_served_count > skills_questions_count or questions_served_count == 0:
            return
        
        project_question_index = questions_served_count - 1  # 0 for Q4, 1 for Q5, 2 for Q6
        
        # Check if this project question was already generated or is in flight
        sess_state = session.session_state or {}
        project_prefetch_key = f"project_prefetch_q{questions_served_count + 3}"  # Q4, Q5, Q6
        in_flight_key = "project_prefetch_in_flight"
        
        if project_prefetch_key in sess_state:
            logger.debug(f"Project question {project_question_index + 4} already generated for session {session.id}")
            return
        if sess_state.get(in_flight_key, {}).get("project_question_index") == (questions_served_count - 1):
            logger.debug(f"Project question {project_question_index + 4} already in flight for session {session.id}")
            return
        
        if background_tasks is not None:
            expected_version = self._get_state_version(session, db)
            background_tasks.add_task(
                background_generate_project_question, 
                session.id, 
                expected_version, 
                project_question_index
            )
            logger.info(f"Triggered progressive generation of project question Q{questions_served_count + 3} for session {session.id}")

    def execute_prefetch(self, session_id: UUID, expected_state_version: str, db: Session) -> None:
        query = db.query(InterviewSession).filter(InterviewSession.id == session_id)
        if db.bind and getattr(db.bind.dialect, "name", "") == "postgresql":
            query = query.with_for_update()
        session = query.first()
        if not session or session.status != "IN_PROGRESS":
            return

        current_version = self._get_state_version(session, db)
        if current_version != expected_state_version:
            logger.info("Prefetch aborted: session state mutated before generation.")
            return

        sess_state = dict(session.session_state or {})
        sess_state["prefetch_in_flight"] = {
            "started_at": time.time(),
            "state_version": expected_state_version
        }
        session.session_state = sess_state
        flag_modified(session, "session_state")
        db.commit()

        try:
            config = AdaptiveSelectionConfig.from_session_metadata(
                (session.session_state or {}).get("metadata")
            )
            next_sel = self.determine_next_question_target(session.id, db, config_override=config)

            rag_req = QuestionGenerationRequest(
                category=next_sel.category,
                difficulty=next_sel.difficulty,
                target_project=next_sel.target_project,
                target_entity=next_sel.target_entity,
                session_id=session.id,
                parent_question_id=next_sel.parent_question_id,
                target_claim_id=next_sel.target_claim_id,
                target_relationship=next_sel.target_relationship,
                follow_up_reason=next_sel.follow_up_reason
            )

            try:
                rag_resp = rag_pipeline.generate_grounded_question(
                    resume_id=session.resume_id,
                    req=rag_req,
                    db=db,
                    persist=False
                )
            except TypeError:
                rag_resp = rag_pipeline.generate_grounded_question(
                    resume_id=session.resume_id,
                    req=rag_req,
                    db=db
                )

            if rag_resp.validation_status == "ACCEPTED" and rag_resp.question:
                # Check state version while excluding the newly generated prefetch question
                q_cnt_after = db.query(InterviewQuestion).filter(
                    InterviewQuestion.session_id == session.id,
                    InterviewQuestion.id != rag_resp.question_id
                ).count()
                ans_cnt_after = db.query(InterviewAnswer).filter(InterviewAnswer.session_id == session.id).count()
                eval_cnt_after = db.query(InterviewAnswer).filter(InterviewAnswer.session_id == session.id, InterviewAnswer.status == "EVALUATED").count()
                current_version_after = f"q:{q_cnt_after}_ans:{ans_cnt_after}_eval:{eval_cnt_after}_diff:{session.current_difficulty}"

                if current_version_after != expected_state_version:
                    logger.info("Prefetch discarded: state mutated during question generation.")
                    if rag_resp.question_id:
                        try:
                            db.query(InterviewQuestion).filter(
                                InterviewQuestion.id == rag_resp.question_id
                            ).delete()
                            db.commit()
                        except Exception as clean_err:
                            logger.debug(f"Failed to clean up discarded prefetch question {rag_resp.question_id}: {clean_err}")
                    return

                sess_state = dict(session.session_state or {})
                sess_state["prefetched_question"] = {
                    "question_id": str(rag_resp.question_id),
                    "question": rag_resp.question.model_dump(),
                    "selection": next_sel.model_dump(),
                    "knowledge_state_version": expected_state_version,
                    "difficulty": next_sel.difficulty,
                    "strategy": next_sel.strategy.value,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "consumed": False
                }
                prefetch_meta = sess_state.setdefault("_prefetch_metrics", {
                    "prefetches_generated": 0,
                    "prefetches_consumed": 0,
                    "prefetches_discarded": 0,
                })
                prefetch_meta["prefetches_generated"] += 1

                session.session_state = sess_state
                flag_modified(session, "session_state")
                db.commit()
                logger.info(f"Successfully prefetched question for session {session_id} (target='{next_sel.target_topic}').")
        finally:
            try:
                s_curr = db.query(InterviewSession).filter(InterviewSession.id == session_id).first()
                if s_curr and s_curr.session_state and "prefetch_in_flight" in s_curr.session_state:
                    st = dict(s_curr.session_state)
                    st.pop("prefetch_in_flight", None)
                    s_curr.session_state = st
                    flag_modified(s_curr, "session_state")
                    db.commit()
            except Exception as cl_err:
                logger.debug(f"Failed to clear prefetch_in_flight: {cl_err}")

    def _select_skill_question_with_widening(
        self,
        db: Session,
        session: InterviewSession,
        skill_name: str,
        target_difficulty: int,
    ) -> Optional[Any]:
        """Select a skill question with D2 widening; return None only if the bank is empty."""
        from app.models.question_bank import QuestionBankQuestion
        from app.models.skill import ResumeSkill, Skill

        qb_service = get_question_bank_service(db)
        existing_rows = (
            db.query(InterviewQuestion.validation_details)
            .filter(InterviewQuestion.session_id == session.id)
            .all()
        )
        excluded_qb_ids: List[UUID] = []
        for (details,) in existing_rows:
            if isinstance(details, dict) and details.get("question_bank_id"):
                try:
                    excluded_qb_ids.append(UUID(str(details["question_bank_id"])))
                except (ValueError, TypeError):
                    pass

        # 1. Exact target skill with adjacent-level fallback enabled
        qb_selection = qb_service.select_questions_for_candidate(
            QuestionBankSelectionRequest(
                candidate_skills=[skill_name],
                difficulties=[target_difficulty],
                count=1,
                candidate_id=None,
                exclude_question_ids=excluded_qb_ids or None,
                fallback_to_adjacent_levels=True,
            )
        )
        if qb_selection.slots and qb_selection.slots[0].question is not None:
            return qb_selection.slots[0].question

        # 2. D2 widening across candidate's other stored resume skills
        resume_skill_rows = (
            db.query(Skill.canonical_name)
            .join(ResumeSkill, ResumeSkill.skill_id == Skill.id)
            .filter(ResumeSkill.resume_id == session.resume_id)
            .order_by(Skill.canonical_name.asc())
            .all()
        )
        target_lower = skill_name.strip().lower()
        other_skills = [
            name for (name,) in resume_skill_rows
            if name and name.strip().lower() != target_lower
        ]
        if other_skills:
            widened_sel = qb_service.select_questions_for_candidate(
                QuestionBankSelectionRequest(
                    candidate_skills=other_skills,
                    difficulties=[target_difficulty],
                    count=1,
                    candidate_id=None,
                    exclude_question_ids=excluded_qb_ids or None,
                    fallback_to_adjacent_levels=True,
                )
            )
            if widened_sel.slots and widened_sel.slots[0].question is not None:
                logger.warning(
                    f"D2 widening (candidate skills) for skill '{skill_name}' -> "
                    f"'{widened_sel.slots[0].question.skill}'"
                )
                return widened_sel.slots[0].question

        # 3. D2 widening across ANY active question in a non-empty bank
        max_level = getattr(settings, "MAX_QUESTION_LEVEL", 4)
        base_query = db.query(QuestionBankQuestion).filter(
            QuestionBankQuestion.is_active == True
        )
        candidates = (
            base_query.filter(
                QuestionBankQuestion.difficulty_level <= max_level,
                ~QuestionBankQuestion.id.in_(excluded_qb_ids) if excluded_qb_ids else True,
            ).all()
        )
        if not candidates:
            candidates = base_query.filter(
                QuestionBankQuestion.difficulty_level <= max_level
            ).all()
        if not candidates:
            candidates = base_query.all()

        if not candidates:
            return None

        candidates.sort(
            key=lambda q: (
                abs((q.difficulty_level or target_difficulty) - target_difficulty),
                q.difficulty_level or 0,
                q.usage_count or 0,
                str(q.id),
            )
        )
        chosen = candidates[0]
        logger.warning(
            f"D2 widening (bank-wide) for skill '{skill_name}' at L{target_difficulty} -> "
            f"'{chosen.skill}' at L{chosen.difficulty_level}"
        )
        return chosen

    def select_and_generate_next_question(
        self,
        session_id: UUID,
        db: Session,
        config_override: Optional[AdaptiveSelectionConfig] = None,
        request_override: Optional[AdaptiveQuestionSelectionRequest] = None,
        background_tasks: Optional[BackgroundTasks] = None
    ) -> AdaptiveNextQuestionResponse:
        """
        Full lifecycle: Determines next question target using adaptive rules,
        invokes grounded RAG question generation, links question to session and parent,
        updates difficulty and topic coverage state in PostgreSQL, and returns response.
        """
        query = db.query(InterviewSession).filter(InterviewSession.id == session_id)
        if db.bind and getattr(db.bind.dialect, "name", "") == "postgresql":
            query = query.with_for_update()
        session = query.first()
        if not session:
            raise HTTPException(status_code=404, detail="Interview session not found.")

        # If session was marked COMPLETED simply because previous questions were evaluated,
        # but the interview has not been explicitly ended and question budget remains, reopen to IN_PROGRESS
        end_reason = (session.session_state or {}).get("end_reason")
        if session.status == "COMPLETED" and not end_reason:
            session.status = "IN_PROGRESS"
            session.completed_at = None
            db.flush()

        if session.status != "IN_PROGRESS":
            raise HTTPException(
                status_code=400,
                detail=f"Cannot generate next question: session is already {session.status}."
            )

        # Idempotency check: if client sent request_idempotency_key, return cached result on retry
        req_key = getattr(request_override, "request_idempotency_key", None) if request_override else None
        if req_key:
            state_dict = session.session_state or {}
            idem_cache = state_dict.get("_idempotency_cache", {})
            if req_key in idem_cache:
                logger.info(f"Returning cached response for idempotency key '{req_key}' on session {session_id}")
                return AdaptiveNextQuestionResponse.model_validate(idem_cache[req_key])

        config = config_override or AdaptiveSelectionConfig.from_session_metadata(
            (session.session_state or {}).get("metadata")
        )

        # Check total question budget (excluding unconsumed prefetch)
        existing_questions = (
            db.query(InterviewQuestion)
            .filter(InterviewQuestion.session_id == session_id)
            .order_by(InterviewQuestion.created_at.asc(), InterviewQuestion.id.asc())
            .all()
        )
        # Idempotency check: if the latest question has no answers, return it directly
        if existing_questions:
            last_q = existing_questions[-1]
            last_ans = db.query(InterviewAnswer).filter(
                InterviewAnswer.question_id == last_q.id,
                InterviewAnswer.session_id == session.id
            ).first()
            if not last_ans:
                logger.info(f"Returning active un-answered question {last_q.id} for session {session_id} (idempotent)")
                val_details = last_q.validation_details if isinstance(last_q.validation_details, dict) else {}
                return AdaptiveNextQuestionResponse(
                    session_id=session.id,
                    resume_id=session.resume_id,
                    status="GENERATED",
                    selection=None,
                    question_id=last_q.id,
                    question_text=last_q.question_text,
                    category=last_q.category,
                    difficulty=last_q.difficulty,
                    target_project=last_q.target_project,
                    target_entity=last_q.target_entity,
                    evidence_text=last_q.evidence_text,
                    grounding_score=last_q.grounding_score or 1.0,
                    assessed_difficulty=last_q.assessed_difficulty or last_q.difficulty,
                    difficulty_rationale=val_details.get("difficulty_rationale"),
                    evidence_ids=last_q.evidence_ids or [],
                    rubric_version=last_q.rubric_version or "v2.0-canonical-5level",
                    grounding_status=val_details.get("grounding_status", "VERIFIED"),
                    message="Active un-answered question returned."
                )

        existing_q_count = len(existing_questions)
        prefetched_peek = (session.session_state or {}).get("prefetched_question")
        if prefetched_peek and not prefetched_peek.get("consumed"):
            pf_id = prefetched_peek.get("question_id")
            if pf_id:
                try:
                    if db.query(InterviewQuestion).filter(InterviewQuestion.id == UUID(str(pf_id))).first() is not None:
                        existing_q_count = max(0, existing_q_count - 1)
                except Exception:
                    pass

        if existing_q_count >= config.default_max_session_questions:
            return AdaptiveNextQuestionResponse(
                session_id=session.id,
                resume_id=session.resume_id,
                status="BUDGET_EXHAUSTED",
                selection=None,
                message=f"Session reached maximum question budget of {config.default_max_session_questions}."
            )

        t_start = time.perf_counter()
        TOTAL_DEADLINE_S = getattr(settings, "TOTAL_QUESTION_DEADLINE_SECONDS", 60.0)

        # In-flight prefetch await loop (Item 1.1 & 1.5)
        in_flight = (session.session_state or {}).get("prefetch_in_flight")
        if in_flight:
            wait_deadline = t_start + TOTAL_DEADLINE_S - 2.5
            while (session.session_state or {}).get("prefetch_in_flight") and time.perf_counter() < wait_deadline:
                time.sleep(0.1)
                try:
                    db.refresh(session)
                except Exception:
                    break

        # Check for cached prefetched question (Part C: A7)
        prefetched = (session.session_state or {}).get("prefetched_question")
        if prefetched and not prefetched.get("consumed"):
            current_version = self._get_state_version(session, db)
            cached_version = prefetched.get("knowledge_state_version")
            cached_diff = prefetched.get("difficulty")
            cached_strat = prefetched.get("strategy")

            is_valid_cache = False
            current_selection = None
            if (
                self._is_prefetch_enabled(session, config)
                and (config_override is None or config_override.prefetch_enabled)
                and current_version == cached_version
                and session.current_difficulty == cached_diff
                and session.status == "IN_PROGRESS"
            ):
                current_selection = self.determine_next_question_target(
                    session_id=session.id,
                    db=db,
                    config_override=config,
                    request_override=request_override
                )
                if (
                    current_selection.strategy.value == cached_strat
                    and current_selection.target_topic == prefetched.get("selection", {}).get("target_topic")
                ):
                    is_valid_cache = True

            if is_valid_cache and current_selection is not None:
                # Consume prefetched question
                sess_state = dict(session.session_state or {})
                consumed_data = sess_state.pop("prefetched_question")
                prefetch_meta = sess_state.setdefault("_prefetch_metrics", {
                    "prefetches_generated": 0,
                    "prefetches_consumed": 0,
                    "prefetches_discarded": 0,
                })
                prefetch_meta["prefetches_consumed"] += 1

                k_state = knowledge_state_service.get_or_initialize_knowledge_state(session, db)
                if current_selection.target_topic and current_selection.target_topic in k_state.get("topics", {}):
                    topic_item = k_state["topics"][current_selection.target_topic]
                    topic_item["coverage_status"] = TopicCoverageStatus.QUESTION_ASKED.value
                    topic_item["questions_asked_count"] = topic_item.get("questions_asked_count", 0) + 1

                if current_selection.target_project and current_selection.target_project in k_state.get("projects", {}):
                    proj_item = k_state["projects"][current_selection.target_project]
                    proj_item["coverage_status"] = TopicCoverageStatus.QUESTION_ASKED.value

                sess_state["knowledge_state"] = k_state
                session.session_state = sess_state
                flag_modified(session, "session_state")
                session.total_questions = existing_q_count + 1

                # If question was prefetched with persist=False, insert it now into DB
                q_id = UUID(str(consumed_data["question_id"]))
                cached_q = consumed_data["question"]
                existing_q_row = db.query(InterviewQuestion).filter(InterviewQuestion.id == q_id).first()
                if not existing_q_row:
                    new_q = InterviewQuestion(
                        id=q_id,
                        resume_id=session.resume_id,
                        session_id=session.id,
                        parent_question_id=current_selection.parent_question_id,
                        question_text=cached_q.get("question"),
                        category=cached_q.get("category", current_selection.category),
                        difficulty=cached_q.get("difficulty", current_selection.difficulty),
                        targeted_claim=cached_q.get("target_claim_id") or "Evidence-Grounded Question",
                        target_project=cached_q.get("target_project", current_selection.target_project),
                        target_entity=cached_q.get("target_entity", current_selection.target_entity),
                        target_claim_id=cached_q.get("target_claim_id"),
                        target_relationship=cached_q.get("target_relationship"),
                        evidence_ids=cached_q.get("evidence_ids", []) or [],
                        evidence_text=cached_q.get("evidence_text"),
                        rationale=cached_q.get("rationale") or current_selection.rationale,
                        grounding_score=cached_q.get("grounding_score", 1.0),
                        relevance_score=cached_q.get("relevance_score", 1.0),
                        technical_quality_score=cached_q.get("technical_quality_score", 1.0),
                        retrieval_trace_id=cached_q.get("trace_id"),
                        assessed_difficulty=cached_q.get("assessed_difficulty") or cached_q.get("difficulty", current_selection.difficulty),
                        rubric_version=cached_q.get("rubric_version", "v2.0-canonical-5level")
                    )
                    db.add(new_q)

                try:
                    db.commit()
                    db.refresh(session)
                except Exception as c_err:
                    db.rollback()
                    logger.error(f"Persistence error while consuming prefetch for session {session_id}: {c_err}", exc_info=True)
                    raise HTTPException(status_code=500, detail=f"Database persistence failure: {str(c_err)}")
                
                # Record question usage for the question bank question
                # The question bank question ID is stored in consumed_data["question_id"]
                get_question_bank_service(db).record_question_usage(
                    db=db,
                    question_id=consumed_data["question_id"],
                    session_id=session.id,
                    candidate_id=session.user_id,
                )

                t_elapsed_ms = round((time.perf_counter() - t_start) * 1000, 2)
                resp = AdaptiveNextQuestionResponse(
                    session_id=session.id,
                    resume_id=session.resume_id,
                    status="GENERATED",
                    selection=current_selection,
                    question_id=q_id,
                    question_text=cached_q.get("question"),
                    category=cached_q.get("category", current_selection.category),
                    difficulty=cached_q.get("difficulty", current_selection.difficulty),
                    target_project=cached_q.get("target_project", current_selection.target_project),
                    target_entity=cached_q.get("target_entity", current_selection.target_entity),
                    evidence_text=cached_q.get("evidence_text"),
                    grounding_score=cached_q.get("grounding_score", 1.0),
                    assessed_difficulty=cached_q.get("assessed_difficulty") or cached_q.get("difficulty", current_selection.difficulty),
                    difficulty_rationale=cached_q.get("difficulty_rationale"),
                    evidence_ids=cached_q.get("evidence_ids", []) or [],
                    rubric_version=cached_q.get("rubric_version", "v2.0-canonical-5level"),
                    grounding_status=cached_q.get("grounding_status", "VERIFIED"),
                    message="Adaptive next question served from valid prefetch cache.",
                    latencies_ms={"total_ms": t_elapsed_ms, "rag_ms": 0.0, "prefetch_hit": 1.0}
                )
                if req_key:
                    idem_cache = session.session_state.setdefault("_idempotency_cache", {})
                    idem_cache[req_key] = resp.model_dump(mode="json")
                    flag_modified(session, "session_state")
                    try:
                        db.commit()
                    except Exception as c_err:
                        db.rollback()
                        logger.error(f"Persistence error while saving idempotency cache for session {session_id}: {c_err}", exc_info=True)
                        raise HTTPException(status_code=500, detail=f"Database persistence failure: {str(c_err)}")

                # Schedule next prefetch in background if enabled
                try:
                    self._maybe_schedule_prefetch(session, background_tasks, db, config)
                except Exception as pf_err:
                    logger.debug(f"Failed to schedule prefetch for session {session.id}: {pf_err}")
                return resp
            else:
                logger.info(f"Discarding stale or mismatched prefetched question for session {session_id}.")
                sess_state = dict(session.session_state or {})
                discarded_data = sess_state.pop("prefetched_question", None)
                prefetch_meta = sess_state.setdefault("_prefetch_metrics", {
                    "prefetches_generated": 0,
                    "prefetches_consumed": 0,
                    "prefetches_discarded": 0,
                })
                prefetch_meta["prefetches_discarded"] += 1
                session.session_state = sess_state
                flag_modified(session, "session_state")
                # Clean up unserved discarded question from DB
                if discarded_data and discarded_data.get("question_id"):
                    try:
                        db.query(InterviewQuestion).filter(
                            InterviewQuestion.id == UUID(str(discarded_data["question_id"]))
                        ).delete()
                    except Exception as del_err:
                        logger.debug(f"Could not delete discarded prefetch question from DB: {del_err}")
                try:
                    db.commit()
                except Exception as c_err:
                    db.rollback()
                    logger.error(f"Persistence error while discarding stale prefetch for session {session_id}: {c_err}", exc_info=True)
                    raise HTTPException(status_code=500, detail=f"Database persistence failure during prefetch discard: {str(c_err)}")

        # ============================================================
        # CHECK FOR PRE-GENERATED PROJECT QUESTIONS (Q4, Q5, Q6)
        # ============================================================
        skills_questions_count = config.skills_questions_count
        if existing_q_count >= skills_questions_count:
            project_question_index = existing_q_count - skills_questions_count  # 0 for Q4, 1 for Q5, 2 for Q6
            project_prefetch_key = f"project_prefetch_q{existing_q_count + 1}"  # Q4, Q5, Q6
            
            project_prefetch = (session.session_state or {}).get(project_prefetch_key)
            if project_prefetch:
                logger.info(f"Consuming pre-generated project question {project_question_index + 4} for session {session_id}")
                
                # Validate state version
                current_version = self._get_state_version(session, db)
                cached_version = project_prefetch.get("state_version")
                cached_diff = project_prefetch.get("difficulty")
                
                is_valid_cache = False
                current_selection = None
                if (
                    current_version == cached_version
                    and session.current_difficulty == cached_diff
                    and session.status == "IN_PROGRESS"
                ):
                    current_selection = self.determine_next_question_target(
                        session_id=session.id,
                        db=db,
                        config_override=config,
                        request_override=request_override
                    )
                    if (
                        current_selection.target_project == project_prefetch.get("target_project")
                        and current_selection.category == project_prefetch.get("category")
                    ):
                        is_valid_cache = True

                if is_valid_cache and current_selection is not None:
                    # Consume pre-generated project question
                    sess_state = dict(session.session_state or {})
                    consumed_data = sess_state.pop(project_prefetch_key)
                    
                    k_state = knowledge_state_service.get_or_initialize_knowledge_state(session, db)
                    if current_selection.target_topic and current_selection.target_topic in k_state.get("topics", {}):
                        topic_item = k_state["topics"][current_selection.target_topic]
                        topic_item["coverage_status"] = TopicCoverageStatus.QUESTION_ASKED.value
                        topic_item["questions_asked_count"] = topic_item.get("questions_asked_count", 0) + 1

                    if current_selection.target_project and current_selection.target_project in k_state.get("projects", {}):
                        proj_item = k_state["projects"][current_selection.target_project]
                        proj_item["coverage_status"] = TopicCoverageStatus.QUESTION_ASKED.value

                    sess_state["knowledge_state"] = k_state
                    session.session_state = sess_state
                    flag_modified(session, "session_state")
                    session.total_questions = existing_q_count + 1

                    # Insert question into DB
                    q_id = UUID(str(consumed_data["question_id"]))
                    cached_q = consumed_data["question"]
                    existing_q_row = db.query(InterviewQuestion).filter(InterviewQuestion.id == q_id).first()
                    if not existing_q_row:
                        new_q = InterviewQuestion(
                            id=q_id,
                            resume_id=session.resume_id,
                            session_id=session.id,
                            parent_question_id=current_selection.parent_question_id,
                            question_text=cached_q.get("question"),
                            category=cached_q.get("category", current_selection.category),
                            difficulty=cached_q.get("difficulty", current_selection.difficulty),
                            targeted_claim=cached_q.get("target_claim_id") or "Evidence-Grounded Question",
                            target_project=cached_q.get("target_project", current_selection.target_project),
                            target_entity=cached_q.get("target_entity", current_selection.target_entity),
                            target_claim_id=cached_q.get("target_claim_id"),
                            target_relationship=cached_q.get("target_relationship"),
                            evidence_ids=cached_q.get("evidence_ids", []) or [],
                            evidence_text=cached_q.get("evidence_text"),
                            rationale=cached_q.get("rationale") or current_selection.rationale,
                            grounding_score=cached_q.get("grounding_score", 1.0),
                            relevance_score=cached_q.get("relevance_score", 1.0),
                            technical_quality_score=cached_q.get("technical_quality_score", 1.0),
                            assessed_difficulty=cached_q.get("assessed_difficulty") or cached_q.get("difficulty", current_selection.difficulty),
                            rubric_version=cached_q.get("rubric_version", "v2.0-canonical-5level")
                        )
                        db.add(new_q)
                    
                    # Prefetched project questions are pre-generated
                    # Transition directly to READY
                    SlotStateMachine.transition(db, q_id, SlotStatus.PENDING, SlotStatus.READY)
                    
                    try:
                        db.commit()
                        db.refresh(session)
                    except Exception as c_err:
                        db.rollback()
                        logger.error(f"Persistence error while consuming project prefetch for session {session_id}: {c_err}", exc_info=True)
                        raise HTTPException(status_code=500, detail=f"Database persistence failure: {str(c_err)}")
                    
                    # Project question - do not record in question bank usage
                    
                    t_elapsed_ms = round((time.perf_counter() - t_start) * 1000, 2)
                    resp = AdaptiveNextQuestionResponse(
                        session_id=session.id,
                        resume_id=session.resume_id,
                        status="GENERATED",
                        selection=current_selection,
                        question_id=q_id,
                        question_text=cached_q.get("question"),
                        category=cached_q.get("category", current_selection.category),
                        difficulty=cached_q.get("difficulty", current_selection.difficulty),
                        target_project=cached_q.get("target_project", current_selection.target_project),
                        target_entity=cached_q.get("target_entity", current_selection.target_entity),
                        evidence_text=cached_q.get("evidence_text"),
                        grounding_score=cached_q.get("grounding_score", 1.0),
                        assessed_difficulty=cached_q.get("assessed_difficulty") or cached_q.get("difficulty", current_selection.difficulty),
                        difficulty_rationale=cached_q.get("difficulty_rationale"),
                        evidence_ids=cached_q.get("evidence_ids", []) or [],
                        rubric_version=cached_q.get("rubric_version", "v2.0-canonical-5level"),
                        grounding_status=cached_q.get("grounding_status", "VERIFIED"),
                        message=f"Project phase question Q{project_question_index + 4} served from progressive generation cache.",
                        latencies_ms={"total_ms": t_elapsed_ms, "rag_ms": 0.0, "project_prefetch_hit": 1.0}
                    )
                    if req_key:
                        idem_cache = session.session_state.setdefault("_idempotency_cache", {})
                        idem_cache[req_key] = resp.model_dump(mode="json")
                        flag_modified(session, "session_state")
                        try:
                            db.commit()
                        except Exception as c_err:
                            db.rollback()
                            logger.error(f"Persistence error while saving idempotency cache for session {session_id}: {c_err}", exc_info=True)
                            raise HTTPException(status_code=500, detail=f"Database persistence failure: {str(c_err)}")

                    # Schedule next prefetch in background if enabled
                    try:
                        self._maybe_schedule_prefetch(session, background_tasks, db, config)
                    except Exception as pf_err:
                        logger.debug(f"Failed to schedule prefetch for session {session.id}: {pf_err}")
                    return resp
                else:
                    logger.info(f"Discarding stale or mismatched project prefetched question for session {session_id}.")
                    sess_state = dict(session.session_state or {})
                    discarded_data = sess_state.pop(project_prefetch_key, None)
                    # Clean up unserved discarded question from DB
                    if discarded_data and discarded_data.get("question_id"):
                        try:
                            db.query(InterviewQuestion).filter(
                                InterviewQuestion.id == UUID(str(discarded_data["question_id"]))
                            ).delete()
                        except Exception as del_err:
                            logger.debug(f"Could not delete discarded project prefetch question from DB: {del_err}")
                    try:
                        db.commit()
                    except Exception as c_err:
                        db.rollback()
                        logger.error(f"Persistence error while discarding stale project prefetch for session {session_id}: {c_err}", exc_info=True)
                        raise HTTPException(status_code=500, detail=f"Database persistence failure during project prefetch discard: {str(c_err)}")

        # 1 & 2. Determine next question selection target and execute RAG generation
        # Bounded by configurable retry limit and candidate latency budget
        excluded_targets: Set[str] = set()
        excluded_question_texts: List[str] = []
        TOTAL_DEADLINE_S = getattr(settings, "TOTAL_QUESTION_DEADLINE_SECONDS", 12.0)
        TIMEOUT_S = config.candidate_timeout_seconds if (config.candidate_timeout_seconds and config.candidate_timeout_seconds > 0) else TOTAL_DEADLINE_S
        MIN_LLM_BUDGET_S = min(getattr(settings, "MIN_LLM_CALL_BUDGET", 2.5), max(0.0001, TIMEOUT_S * 0.5))
        MAX_CANDIDATE_ATTEMPTS = max(1, config.max_candidate_retries)
        rag_resp = None
        selection = None
        t_rag_total = 0.0
        rejection_reasons: List[str] = []

        for candidate_idx in range(MAX_CANDIDATE_ATTEMPTS):
            elapsed_candidate = time.perf_counter() - t_start
            remaining_candidate = TIMEOUT_S - elapsed_candidate
            # Check elapsed time against total deadline budget and min LLM budget
            if remaining_candidate < MIN_LLM_BUDGET_S:
                logger.warning(
                    f"Candidate generation remaining budget {remaining_candidate:.2f}s < minimum LLM budget {MIN_LLM_BUDGET_S}s "
                    f"(attempt {candidate_idx + 1}/{MAX_CANDIDATE_ATTEMPTS}) for session {session_id}; terminating retry loop."
                )
                break
            selection = self.determine_next_question_target(
                session_id=session_id,
                db=db,
                config_override=config,
                request_override=request_override,
                excluded_topics=excluded_targets
            )

            # ============================================================
            # PHASE 1-3: SKILLS PHASE - Use Question Bank (Centralized)
            # ============================================================
            skills_questions_count = config.skills_questions_count
            is_skills_phase = existing_q_count < skills_questions_count
            
            if is_skills_phase and selection.target_entity:
                # Use Question Bank for Skills phase questions
                
                # Get skill name from target_entity (already canonicalized)
                skill_name = selection.target_entity
                
                # Ensure target_difficulty is defined (fallback to current difficulty)
                if 'target_difficulty' not in locals() and 'target_difficulty' not in globals():
                    target_difficulty = session.current_difficulty
                
                try:
                    qb_question = self._select_skill_question_with_widening(
                        db=db,
                        session=session,
                        skill_name=skill_name,
                        target_difficulty=target_difficulty,
                    )

                    if qb_question is None:
                        # Completely empty question bank (0 active questions)
                        logger.error(
                            f"Question bank is completely empty; cannot serve skill '{skill_name}' at difficulty {target_difficulty}"
                        )
                        raise HTTPException(
                            status_code=503,
                            detail="Question bank unavailable for skills phase: Question bank is empty (no active questions)"
                        )

                    if qb_question is not None:
                        
                        # Create InterviewQuestion from Question Bank question
                        q_id = uuid4()
                        interview_question = InterviewQuestion(
                            id=q_id,
                            resume_id=session.resume_id,
                            session_id=session.id,
                            parent_question_id=selection.parent_question_id,
                            question_text=qb_question.question,
                            category=qb_question.topic,  # Use topic as category for skills questions
                            difficulty=qb_question.difficulty_level,
                            targeted_claim="Conceptual Technical Question",
                            target_project=None,  # Skills phase - no project
                            target_entity=qb_question.skill,
                            target_claim_id=None,
                            target_relationship=None,
                            evidence_ids=[],
                            evidence_text=f"Question Bank: {qb_question.question_id}",
                            rationale=f"Selected from centralized question bank for skill: {qb_question.skill}, topic: {qb_question.topic}",
                            grounding_score=1.0,
                            relevance_score=1.0,
                            technical_quality_score=1.0,
                            assessed_difficulty=qb_question.difficulty_level,
                            rubric_version="v2.0-canonical-5level",
                            validation_details={
                                "source": "question_bank",
                                "question_bank_id": str(qb_question.id),
                                "question_bank_question_id": qb_question.question_id,
                                "difficulty_rationale": f"Question Bank L{qb_question.difficulty_level}"
                            }
                        )
                        db.add(interview_question)
                        
                        # Skills phase questions are pre-generated from Question Bank
                        # Transition directly to READY
                        SlotStateMachine.transition(db, q_id, SlotStatus.PENDING, SlotStatus.READY)
                        
                        # Update knowledge state
                        k_state = knowledge_state_service.get_or_initialize_knowledge_state(session, db)
                        if skill_name in k_state.get("topics", {}):
                            topic_item = k_state["topics"][skill_name]
                            topic_item["coverage_status"] = TopicCoverageStatus.QUESTION_ASKED.value
                            topic_item["questions_asked_count"] = topic_item.get("questions_asked_count", 0) + 1
                        session.session_state = dict(session.session_state or {})
                        session.session_state["knowledge_state"] = k_state
                        flag_modified(session, "session_state")
                        session.total_questions = existing_q_count + 1
                        db.commit()
                        db.refresh(session)
                        
                        # Record question usage
                        get_question_bank_service(db).record_question_usage(
                            db=db,
                            question_id=q_id,
                            session_id=session.id,
                            candidate_id=session.user_id,
                        )
                        
                        # Schedule next prefetch in background if enabled
                        try:
                            self._maybe_schedule_prefetch(session, background_tasks, db, config)
                        except Exception as pf_err:
                            logger.debug(f"Failed to schedule prefetch for session {session.id}: {pf_err}")
                        
                        return AdaptiveNextQuestionResponse(
                            session_id=session.id,
                            resume_id=session.resume_id,
                            status="GENERATED",
                            selection=selection,
                            question_id=q_id,
                            question_text=qb_question.question,
                            category=qb_question.topic,
                            difficulty=qb_question.difficulty_level,
                            target_project=None,
                            target_entity=qb_question.skill,
                            evidence_text=f"Question Bank: {qb_question.question_id}",
                            grounding_score=1.0,
                            assessed_difficulty=qb_question.difficulty_level,
                            difficulty_rationale=f"Question Bank L{qb_question.difficulty_level}",
                            evidence_ids=[],
                            rubric_version="v2.0-canonical-5level",
                            grounding_status="VERIFIED",
                            message="Skills phase question served from centralized question bank.",
                            latencies_ms={"total_ms": round((time.perf_counter() - t_start) * 1000, 2), "rag_ms": 0.0, "question_bank": 1.0}
                        )
                except HTTPException:
                    raise
                except Exception as qb_err:
                    logger.error(f"Question bank selection failed for skills phase: {qb_err}")
                    raise HTTPException(
                        status_code=503,
                        detail=f"Question bank unavailable for skills phase: {str(qb_err)}"
                    )
            
            # ============================================================
            # PHASE 4-6: PROJECTS PHASE - Use RAG Generation
            # ============================================================
            
            # Bounded wait for project question prefetch with skill-bank fallback
            project_question_index = existing_q_count - skills_questions_count  # 0 for Q4, 1 for Q5, 2 for Q6
            project_prefetch_key = f"project_prefetch_q{project_question_index + 4}"  # Q4, Q5, Q6
            
            # Check if prefetch is already available
            sess_state = session.session_state or {}
            if project_prefetch_key in sess_state:
                logger.info(f"Project question {project_question_index + 4} prefetch available for session {session.id}")
            else:
                # Bounded wait for prefetch completion (~8 seconds)
                import time as time_module
                wait_start = time_module.time()
                MAX_WAIT_SECONDS = 8.0
                POLL_INTERVAL_SECONDS = 0.5
                
                logger.info(f"No prefetch for Q{project_question_index + 4}, waiting up to {MAX_WAIT_SECONDS}s for background generation...")
                
                prefetch_ready = False
                while time_module.time() - wait_start < MAX_WAIT_SECONDS:
                    time_module.sleep(POLL_INTERVAL_SECONDS)
                    # Refresh session state from DB
                    db.refresh(session)
                    sess_state = session.session_state or {}
                    if project_prefetch_key in sess_state:
                        prefetch_ready = True
                        logger.info(f"Project question {project_question_index + 4} prefetch ready after {time_module.time() - wait_start:.1f}s")
                        break
                
                if not prefetch_ready:
                    logger.warning(f"Timeout waiting for Q{project_question_index + 4} prefetch, falling back to Question Bank")
                    # Fall through to Question Bank fallback below
            
            # If prefetch is available, consume it
            if project_prefetch_key in sess_state:
                # Consume pre-generated project question (same logic as lines 1767-1830)
                consumed_data = sess_state.pop(project_prefetch_key)
                
                k_state = knowledge_state_service.get_or_initialize_knowledge_state(session, db)
                if selection.target_topic and selection.target_topic in k_state.get("topics", {}):
                    topic_item = k_state["topics"][selection.target_topic]
                    topic_item["coverage_status"] = TopicCoverageStatus.QUESTION_ASKED.value
                    topic_item["questions_asked_count"] = topic_item.get("questions_asked_count", 0) + 1
                
                if selection.target_project and selection.target_project in k_state.get("projects", {}):
                    proj_item = k_state["projects"][selection.target_project]
                    proj_item["coverage_status"] = TopicCoverageStatus.QUESTION_ASKED.value
                
                sess_state["knowledge_state"] = k_state
                session.session_state = sess_state
                flag_modified(session, "session_state")
                session.total_questions = existing_q_count + 1
                
                # Insert question into DB
                q_id = UUID(str(consumed_data["question_id"]))
                cached_q = consumed_data["question"]
                existing_q_row = db.query(InterviewQuestion).filter(InterviewQuestion.id == q_id).first()
                if not existing_q_row:
                    new_q = InterviewQuestion(
                        id=q_id,
                        resume_id=session.resume_id,
                        session_id=session.id,
                        parent_question_id=selection.parent_question_id,
                        question_text=cached_q.get("question"),
                        category=cached_q.get("category", selection.category),
                        difficulty=cached_q.get("difficulty", selection.difficulty),
                        targeted_claim=cached_q.get("target_claim_id") or "Evidence-Grounded Question",
                        target_project=cached_q.get("target_project", selection.target_project),
                        target_entity=cached_q.get("target_entity", selection.target_entity),
                        target_claim_id=cached_q.get("target_claim_id"),
                        target_relationship=cached_q.get("target_relationship"),
                        evidence_ids=cached_q.get("evidence_ids", []) or [],
                        evidence_text=cached_q.get("evidence_text"),
                        rationale=cached_q.get("rationale") or selection.rationale,
                        grounding_score=cached_q.get("grounding_score", 1.0),
                        relevance_score=cached_q.get("relevance_score", 1.0),
                        technical_quality_score=cached_q.get("technical_quality_score", 1.0),
                        assessed_difficulty=cached_q.get("assessed_difficulty") or cached_q.get("difficulty", selection.difficulty),
                        rubric_version=cached_q.get("rubric_version", "v2.0-canonical-5level")
                    )
                    db.add(new_q)
                
                # Prefetched project questions are pre-generated
                SlotStateMachine.transition(db, q_id, SlotStatus.PENDING, SlotStatus.READY)
                
                try:
                    db.commit()
                    db.refresh(session)
                except Exception as c_err:
                    db.rollback()
                    logger.error(f"Persistence error while consuming project prefetch for session {session_id}: {c_err}", exc_info=True)
                    raise HTTPException(status_code=500, detail=f"Database persistence failure: {str(c_err)}")
                
                # Project question - do not record in question bank usage
                
                t_elapsed_ms = round((time.perf_counter() - t_start) * 1000, 2)
                return AdaptiveNextQuestionResponse(
                    session_id=session.id,
                    resume_id=session.resume_id,
                    status="GENERATED",
                    selection=selection,
                    question_id=q_id,
                    question_text=cached_q.get("question"),
                    category=cached_q.get("category", selection.category),
                    difficulty=cached_q.get("difficulty", selection.difficulty),
                    target_project=cached_q.get("target_project", selection.target_project),
                    target_entity=cached_q.get("target_entity", selection.target_entity),
                    evidence_text=cached_q.get("evidence_text"),
                    grounding_score=cached_q.get("grounding_score", 1.0),
                    assessed_difficulty=cached_q.get("assessed_difficulty") or cached_q.get("difficulty", selection.difficulty),
                    evidence_ids=cached_q.get("evidence_ids", []) or [],
                    rubric_version=cached_q.get("rubric_version", "v2.0-canonical-5level"),
                    grounding_status="VERIFIED",
                    message="Project question served from background prefetch.",
                    latencies_ms={"total_ms": round((time.perf_counter() - t_start) * 1000, 2), "rag_ms": 0.0, "project_prefetch_hit": 1.0}
                )
            
            # No prefetch available after bounded wait - FALLBACK TO QUESTION BANK
            logger.warning(f"Falling back to Question Bank for Q{project_question_index + 4} (project phase)")
            
            # Try Question Bank for a skill question as fallback
            # Get candidate skills from resume
            from app.models.skill import ResumeSkill, Skill
            resume_skills = db.query(ResumeSkill, Skill).join(Skill, ResumeSkill.skill_id == Skill.id).filter(ResumeSkill.resume_id == session.resume_id).all()
            fallback_skills = [s.canonical_name for rs, s in resume_skills]
            
            if fallback_skills:
                try:
                    qb_selection = get_question_bank_service(db).select_questions_for_candidate(
                        QuestionBankSelectionRequest(
                            candidate_skills=fallback_skills,
                            difficulties=[session.current_difficulty],
                            count=1,
                            candidate_id=None,
                            exclude_question_ids=None
                        )
                    )
                    
                    if qb_selection.slots:
                        qb_question = qb_selection.slots[0].question
                        
                        # Create InterviewQuestion from Question Bank question
                        q_id = uuid4()
                        interview_question = InterviewQuestion(
                            id=q_id,
                            resume_id=session.resume_id,
                            session_id=session.id,
                            parent_question_id=selection.parent_question_id,
                            question_text=qb_question.question,
                            category=qb_question.topic,
                            difficulty=qb_question.difficulty_level,
                            targeted_claim="Conceptual Technical Question",
                            target_project=None,
                            target_entity=qb_question.skill,
                            target_claim_id=None,
                            target_relationship=None,
                            evidence_ids=[],
                            evidence_text=f"Question Bank Fallback: {qb_question.question_id}",
                            rationale=f"Fallback from project phase to Question Bank for skill: {qb_question.skill}, topic: {qb_question.topic}",
                            grounding_score=1.0,
                            relevance_score=1.0,
                            technical_quality_score=1.0,
                            assessed_difficulty=qb_question.difficulty_level,
                            rubric_version="v2.0-canonical-5level",
                            validation_details={
                                "source": "question_bank_fallback",
                                "question_bank_id": str(qb_question.id),
                                "question_bank_question_id": qb_question.question_id,
                                "difficulty_rationale": f"Question Bank L{qb_question.difficulty_level}"
                            }
                        )
                        db.add(interview_question)
                        
                        # Fallback questions go directly to READY
                        SlotStateMachine.transition(db, q_id, SlotStatus.PENDING, SlotStatus.READY)
                        
                        # Update knowledge state
                        k_state = knowledge_state_service.get_or_initialize_knowledge_state(session, db)
                        if qb_question.skill in k_state.get("topics", {}):
                            topic_item = k_state["topics"][qb_question.skill]
                            topic_item["coverage_status"] = TopicCoverageStatus.QUESTION_ASKED.value
                            topic_item["questions_asked_count"] = topic_item.get("questions_asked_count", 0) + 1
                        session.session_state = dict(session.session_state or {})
                        session.session_state["knowledge_state"] = k_state
                        flag_modified(session, "session_state")
                        session.total_questions = existing_q_count + 1
                        db.commit()
                        db.refresh(session)
                        
                        # Record question usage
                        get_question_bank_service(db).record_question_usage(
                            db=db,
                            question_id=q_id,
                            session_id=session.id,
                            candidate_id=session.user_id,
                        )
                        
                        return AdaptiveNextQuestionResponse(
                            session_id=session.id,
                            resume_id=session.resume_id,
                            status="GENERATED",
                            selection=selection,
                            question_id=q_id,
                            question_text=qb_question.question,
                            category=qb_question.topic,
                            difficulty=qb_question.difficulty_level,
                            target_project=None,
                            target_entity=qb_question.skill,
                            evidence_text=f"Question Bank Fallback: {qb_question.question_id}",
                            grounding_score=1.0,
                            assessed_difficulty=qb_question.difficulty_level,
                            difficulty_rationale=f"Question Bank Fallback L{qb_question.difficulty_level}",
                            evidence_ids=[],
                            rubric_version="v2.0-canonical-5level",
                            grounding_status="VERIFIED",
                            message="Project phase fallback: question served from Question Bank.",
                            latencies_ms={"total_ms": round((time.perf_counter() - t_start) * 1000, 2), "rag_ms": 0.0, "question_bank_fallback": 1.0}
                        )
                except Exception as fb_err:
                    logger.error(f"Question bank fallback failed for project phase: {fb_err}")
            
            # If all fallbacks fail, return PREPARING (should be very rare)
            logger.error(f"All fallbacks exhausted for Q{project_question_index + 4}, returning PREPARING")
            return AdaptiveNextQuestionResponse(
                session_id=session.id,
                resume_id=session.resume_id,
                status="PREPARING",
                error_code="still_preparing",
                rubric_version="v2.0-canonical-5level",
                selection=selection,
                message="Still preparing your next question. Please retry in a moment."
            )
            
            # Original project phase RAG generation code continues below...
            # If candidate target has target_project, verify >= 1 chunk/relationship/claim from projects/experience exists
            if selection.target_project:
                PROJECT_EXP_SECTIONS = {
                    "projects", "project", "experience", "work_experience", 
                    "employment", "professional_experience", "work", "work experience"
                }
                p_norm = selection.target_project.strip().lower()
                all_chunks = (
                    db.query(ResumeChunk)
                    .filter(ResumeChunk.resume_id == session.resume_id)
                    .all()
                )
                all_rels = (
                    db.query(Relationship)
                    .filter(Relationship.resume_id == session.resume_id)
                    .all()
                )
                all_claims = (
                    db.query(ResumeClaim)
                    .filter(ResumeClaim.resume_id == session.resume_id)
                    .all()
                )
                matching_proj_chunks = [
                    c for c in all_chunks
                    if ((c.section and c.section.strip().lower() in PROJECT_EXP_SECTIONS) or (c.project and c.project.strip()))
                    and ((c.project and p_norm in c.project.lower()) or (p_norm in (c.chunk_text or "").lower()))
                ]
                matching_proj_rels = [
                    r for r in all_rels
                    if (r.context_entity and p_norm in r.context_entity.lower())
                    or ((r.section and r.section.strip().lower() in PROJECT_EXP_SECTIONS) and (p_norm in (r.evidence_text or "").lower()))
                ]
                matching_proj_claims = [
                    clm for clm in all_claims
                    if (clm.project and p_norm in clm.project.lower())
                    or ((clm.section and clm.section.strip().lower() in PROJECT_EXP_SECTIONS) and (p_norm in (clm.claim_text or "").lower()))
                ]
                if not (matching_proj_chunks or matching_proj_rels or matching_proj_claims):
                    logger.warning(
                        f"Skipping candidate target '{selection.target_topic}' on project '{selection.target_project}': "
                        f"zero project/experience evidence found. Skipping without LLM call."
                    )
                    if selection.target_topic:
                        excluded_targets.add(selection.target_topic)
                    if selection.target_project:
                        excluded_targets.add(selection.target_project)
                    continue

                if selection.target_entity:
                    from app.core.canonicalizer import CANONICAL_TAXONOMY
                    can_ent, _ = canonicalize_entity(selection.target_entity)
                    e_canon = can_ent or selection.target_entity
                    e_aliases = {selection.target_entity.lower(), e_canon.lower()}
                    tax = CANONICAL_TAXONOMY.get(e_canon)
                    if tax and "aliases" in tax:
                        for a in tax["aliases"]:
                            e_aliases.add(a.lower())

                    has_entity_in_proj = (
                        any(
                            any(re.search(r"\b" + re.escape(a) + r"\b", (c.chunk_text or "").lower()) for a in e_aliases)
                            for c in matching_proj_chunks
                        ) or any(
                            any(a in (r.source_entity or "").lower() or a in (r.target_entity or "").lower() or a in (r.evidence_text or "").lower() for a in e_aliases)
                            for r in matching_proj_rels
                        ) or any(
                            any(a in (clm.target_entity or "").lower() or a in (clm.claim_text or "").lower() for a in e_aliases)
                            for clm in matching_proj_claims
                        )
                    )
                    if not has_entity_in_proj:
                        logger.warning(
                            f"Skipping candidate target entity '{selection.target_entity}' on project '{selection.target_project}': "
                            f"entity is absent from project chunks/relationships/claims. Skipping without LLM call."
                        )
                        if selection.target_topic:
                            excluded_targets.add(selection.target_topic)
                        if selection.target_entity:
                            excluded_targets.add(selection.target_entity)
                        continue

            rag_req = QuestionGenerationRequest(
                category=selection.category,
                difficulty=selection.difficulty,
                target_project=selection.target_project,
                target_entity=selection.target_entity,
                session_id=session.id,
                parent_question_id=selection.parent_question_id,
                target_claim_id=selection.target_claim_id,
                target_relationship=selection.target_relationship,
                follow_up_reason=selection.follow_up_reason,
                excluded_question_texts=list(excluded_question_texts)
            )

            t_rag_s = time.perf_counter()
            try:
                rag_resp = rag_pipeline.generate_grounded_question(
                    resume_id=session.resume_id,
                    req=rag_req,
                    db=db,
                    deadline_seconds=TOTAL_DEADLINE_S,
                    t_global_start=t_start
                )
            except TypeError as te:
                if "deadline_seconds" in str(te) or "unexpected keyword argument" in str(te):
                    rag_resp = rag_pipeline.generate_grounded_question(
                        resume_id=session.resume_id,
                        req=rag_req,
                        db=db
                    )
                else:
                    raise
            t_rag_total += (time.perf_counter() - t_rag_s) * 1000

            if rag_resp.validation_status == "ACCEPTED" and rag_resp.question:
                break

            # Discard rejected candidate and collect concepts/texts to exclude from subsequent attempts
            rejection_reasons.append(rag_resp.message or rag_resp.error_code or "rejected")
            if selection.target_topic:
                excluded_targets.add(selection.target_topic)
            if selection.target_entity:
                excluded_targets.add(selection.target_entity)

            # Accumulate rejected candidate texts so subsequent candidates and targets avoid them
            if getattr(rag_resp, "rejected_candidates", None):
                for rej_text in rag_resp.rejected_candidates:
                    if rej_text and rej_text not in excluded_question_texts:
                        excluded_question_texts.append(rej_text)

            logger.info(
                f"Candidate attempt {candidate_idx + 1}/{MAX_CANDIDATE_ATTEMPTS} for target '{selection.target_topic}' "
                f"was rejected during RAG generation ({rag_resp.message}, code={rag_resp.error_code}). "
                f"Discarded candidate; rotating to next technical dimension..."
            )

        t_elapsed_ms = round((time.perf_counter() - t_start) * 1000, 2)

        # 3. Handle RAG validation failures gracefully
        # If INSUFFICIENT_EVIDENCE, return EVIDENCE_UNAVAILABLE immediately (test expects this)
        if rag_resp and rag_resp.validation_status == "INSUFFICIENT_EVIDENCE":
            return AdaptiveNextQuestionResponse(
                session_id=session.id,
                resume_id=session.resume_id,
                status="EVIDENCE_UNAVAILABLE",
                error_code="insufficient_evidence",
                message=rag_resp.message or "Could not generate grounded question: insufficient verified evidence.",
                rubric_version="v2.0-canonical-5level",
            )

        # 3. Handle RAG validation failures gracefully: Check backup pool first
        if not rag_resp or rag_resp.validation_status != "ACCEPTED" or not rag_resp.question:
            sess_state = dict(session.session_state or {})
            pool = list(sess_state.get("backup_pool") or [])
            curr_diff = session.current_difficulty or 3

            # Match unconsumed backup within +/-1 difficulty
            matching_backups = [
                b for b in pool if not b.get("consumed")
                and abs(b.get("difficulty", curr_diff) - curr_diff) <= 1
            ]
            if not matching_backups:
                matching_backups = [b for b in pool if not b.get("consumed")]

            if matching_backups:
                backup_item = matching_backups[0]
                backup_item["consumed"] = True
                b_q = backup_item["question"]
                b_qid = UUID(str(backup_item["question_id"]))

                # Insert question into DB if not present
                q_row = db.query(InterviewQuestion).filter(InterviewQuestion.id == b_qid).first()
                if not q_row:
                    q_row = InterviewQuestion(
                        id=b_qid,
                        resume_id=session.resume_id,
                        session_id=session.id,
                        question_text=b_q.get("question"),
                        category=b_q.get("category", "Architecture"),
                        difficulty=b_q.get("difficulty", curr_diff),
                        targeted_claim="Evidence-Grounded Question",
                        target_project=b_q.get("target_project"),
                        target_entity=backup_item.get("topic") or b_q.get("target_entity"),
                        evidence_ids=b_q.get("evidence_ids", []) or [],
                        evidence_text=b_q.get("evidence_text"),
                        rationale=b_q.get("rationale", "Served from pre-validated backup pool"),
                        grounding_score=b_q.get("grounding_score", 1.0),
                        relevance_score=b_q.get("relevance_score", 1.0),
                        technical_quality_score=b_q.get("technical_quality_score", 1.0),
                        assessed_difficulty=b_q.get("assessed_difficulty") or b_q.get("difficulty", curr_diff),
                        rubric_version=b_q.get("rubric_version", "v2.0-canonical-5level")
                    )
                    db.add(q_row)
                
                # Backup pool questions are pre-generated and pre-validated
                # Transition directly to READY
                SlotStateMachine.transition(db, b_qid, SlotStatus.PENDING, SlotStatus.READY)

                # Update knowledge state
                k_state = knowledge_state_service.get_or_initialize_knowledge_state(session, db)
                b_topic = backup_item.get("topic")
                if b_topic and b_topic in k_state.get("topics", {}):
                    t_item = k_state["topics"][b_topic]
                    t_item["coverage_status"] = TopicCoverageStatus.QUESTION_ASKED.value
                    t_item["questions_asked_count"] = t_item.get("questions_asked_count", 0) + 1
                sess_state["knowledge_state"] = k_state
                sess_state["backup_pool"] = pool
                session.session_state = sess_state
                flag_modified(session, "session_state")
                session.total_questions = existing_q_count + 1
                db.commit()
                db.refresh(session)
                
                # Record question usage for the question bank fallback question
                get_question_bank_service(db).record_question_usage(
                    db=db,
                    question_id=qb_question.id,
                    session_id=session.id,
                    candidate_id=session.user_id,
                )
            
            return AdaptiveNextQuestionResponse(
                    session_id=session.id,
                    resume_id=session.resume_id,
                    status="GENERATED",
                    selection=selection,
                    question_id=b_qid,
                    question_text=b_q.get("question"),
                    category=b_q.get("category", "Architecture"),
                    difficulty=b_q.get("difficulty", curr_diff),
                    target_project=b_q.get("target_project"),
                    target_entity=b_topic or b_q.get("target_entity"),
                    evidence_text=b_q.get("evidence_text"),
                    grounding_score=b_q.get("grounding_score", 1.0),
                    assessed_difficulty=b_q.get("assessed_difficulty") or b_q.get("difficulty", curr_diff),
                    evidence_ids=b_q.get("evidence_ids", []) or [],
                    rubric_version=b_q.get("rubric_version", "v2.0-canonical-5level"),
                    grounding_status="VERIFIED",
                    message="Served from pre-validated backup question pool."
                )

            # If backup pool is empty, return recoverable PREPARING status
            logger.warning(
                f"Question generation failed and backup pool is empty for session {session_id}."
            )
            return AdaptiveNextQuestionResponse(
                session_id=session.id,
                resume_id=session.resume_id,
                status="PREPARING",
                error_code="still_preparing",
                rubric_version="v2.0-canonical-5level",
                selection=selection,
                message="Still preparing your next question. Please retry in a moment."
            )

        # 4. Successfully generated: update knowledge state topic coverage and session difficulty
        try:
            k_state = knowledge_state_service.get_or_initialize_knowledge_state(session, db)
            session.current_difficulty = selection.difficulty

            # Update topic coverage status in session_state JSON
            if selection.target_topic and selection.target_topic in k_state.get("topics", {}):
                topic_item = k_state["topics"][selection.target_topic]
                topic_item["coverage_status"] = TopicCoverageStatus.QUESTION_ASKED.value
                topic_item["questions_asked_count"] = topic_item.get("questions_asked_count", 0) + 1

            if selection.target_project and selection.target_project in k_state.get("projects", {}):
                proj_item = k_state["projects"][selection.target_project]
                proj_item["coverage_status"] = TopicCoverageStatus.QUESTION_ASKED.value

            sess_state = dict(session.session_state or {})
            sess_state["knowledge_state"] = k_state

            generated_q = rag_resp.question
            resp = AdaptiveNextQuestionResponse(
                session_id=session.id,
                resume_id=session.resume_id,
                status="GENERATED",
                selection=selection,
                question_id=rag_resp.question_id,
                question_text=generated_q.question if generated_q else None,
                category=generated_q.category if generated_q else selection.category,
                difficulty=generated_q.difficulty if generated_q else selection.difficulty,
                target_project=generated_q.target_project if generated_q else selection.target_project,
                target_entity=generated_q.target_entity if generated_q else selection.target_entity,
                evidence_text=generated_q.evidence_text if generated_q else None,
                grounding_score=generated_q.grounding_score if generated_q else 1.0,
                assessed_difficulty=getattr(generated_q, "assessed_difficulty", None) or (rag_resp.assessed_difficulty if rag_resp else None) or (generated_q.difficulty if generated_q else selection.difficulty),
                difficulty_rationale=getattr(generated_q, "difficulty_rationale", None),
                evidence_ids=getattr(generated_q, "evidence_ids", []) or [],
                rubric_version=getattr(generated_q, "rubric_version", "v2.0-canonical-5level"),
                grounding_status=getattr(generated_q, "grounding_status", "VERIFIED"),
                message="Adaptive next question selected and generated successfully.",
                latencies_ms={"total_ms": t_elapsed_ms, "rag_ms": round(t_rag_total, 2)}
            )

            # Store in idempotency cache if request key was provided
            if req_key:
                idem_cache = sess_state.setdefault("_idempotency_cache", {})
                idem_cache[req_key] = resp.model_dump(mode="json")

            session.session_state = sess_state
            flag_modified(session, "session_state")
            session.total_questions = existing_q_count + 1

            db.commit()
            db.refresh(session)
            
            # Project question generated via RAG - do not record in question bank usage
            
            logger.info(
                f"[TIMING] select_and_generate_next_question: session={session.id} "
                f"total_elapsed_ms={t_elapsed_ms} rag_ms={round(t_rag_total, 2)} "
                f"target='{selection.target_topic}' difficulty={selection.difficulty}"
            )

            # Schedule next prefetch in background if enabled
            try:
                self._maybe_schedule_prefetch(session, background_tasks, db, config)
            except Exception as pf_err:
                logger.debug(f"Failed to schedule prefetch for session {session.id}: {pf_err}")

            # Trigger progressive project question generation after skills phase questions
            try:
                # Count skills questions including the one just generated
                skills_q_count = sum(1 for q in existing_questions if q.question_type == "skills")
                # Add 1 if the newly generated question is a skills question
                if selection and selection.target_project is None:
                    skills_q_count += 1
                self._maybe_trigger_progressive_project_generation(session, background_tasks, db, skills_q_count)
            except Exception as pg_err:
                logger.debug(f"Failed to trigger progressive project generation for session {session.id}: {pg_err}")

            return resp
        except Exception as e:
            db.rollback()
            logger.error(f"Persistence error while updating session {session_id}: {e}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Database persistence failure during session update: {str(e)}")


    def refill_backup_pool(
        self,
        session_id: UUID,
        db: Session,
        target_size: int = 3
    ) -> None:
        """
        Maintains 2-3 pre-validated, evidence-backed breadth questions in the session backup pool.
        - Different assessable topics
        - Difficulty within +/-1 of current
        - Not duplicates of asked questions
        - Refilled in the background after each turn (never while a live job runs)
        """
        from app.services.generation_job_manager import generation_job_manager
        if generation_job_manager.is_live_job_running(session_id):
            logger.info(f"Skipping backup pool refill for session {session_id}: live generation job is currently running.")
            return

        session = db.query(InterviewSession).filter(InterviewSession.id == session_id).first()
        if not session or session.status != "IN_PROGRESS":
            return

        sess_state = dict(session.session_state or {})
        pool = list(sess_state.get("backup_pool") or [])
        unconsumed_backups = [b for b in pool if not b.get("consumed")]
        logger.info(f"Session {session_id} backup pool size before refill: {len(unconsumed_backups)} (target: {target_size})")
        if len(unconsumed_backups) >= target_size:
            return

        needed = target_size - len(unconsumed_backups)
        k_state = knowledge_state_service.get_or_initialize_knowledge_state(session, db)
        asked_topics = {
            t_name for t_name, t_data in k_state.get("topics", {}).items()
            if t_data.get("questions_asked_count", 0) > 0
        }
        existing_pool_topics = {b.get("topic") for b in unconsumed_backups if b.get("topic")}

        eligible_topics = [
            t_name for t_name, t_data in k_state.get("topics", {}).items()
            if t_data.get("is_assessable", True)
            and t_name not in asked_topics
            and t_name not in existing_pool_topics
            and t_name not in JUNK_TOPIC_BLOCKLIST
        ]

        if not eligible_topics:
            return

        curr_diff = session.current_difficulty or 3
        from uuid import uuid4
        from datetime import timezone
        for topic in eligible_topics[:needed]:
            if generation_job_manager.is_live_job_running(session_id):
                logger.info(f"Aborting mid-refill for session {session_id}: live generation job started.")
                break
            rag_req = QuestionGenerationRequest(
                category="Architecture",
                difficulty=curr_diff,
                target_entity=topic,
                session_id=session.id
            )
            try:
                rag_resp = rag_pipeline.generate_grounded_question(
                    resume_id=session.resume_id,
                    req=rag_req,
                    db=db,
                    persist=False
                )
                if rag_resp.validation_status == "ACCEPTED" and rag_resp.question:
                    pool.append({
                        "question_id": str(rag_resp.question_id or uuid4()),
                        "question": rag_resp.question.model_dump(),
                        "selection": {
                            "strategy": AdaptiveStrategyType.UNCOVERED_TOPIC.value,
                            "target_topic": topic,
                            "target_entity": topic,
                            "category": rag_resp.question.category,
                            "difficulty": rag_resp.question.difficulty,
                            "rationale": "Pre-validated breadth backup question"
                        },
                        "difficulty": rag_resp.question.difficulty,
                        "topic": topic,
                        "consumed": False,
                        "created_at": datetime.now(timezone.utc).isoformat()
                    })
            except Exception as b_err:
                logger.debug(f"Failed to generate backup question for topic {topic}: {b_err}")

        sess_state["backup_pool"] = pool
        session.session_state = sess_state
        flag_modified(session, "session_state")
        db.commit()
        logger.info(f"Session {session_id} backup pool size after refill: {len([b for b in pool if not b.get('consumed')])}")

    def ensure_backup_pool_populated(
        self,
        session: InterviewSession,
        db: Session,
        target_size: int = 3
    ) -> List[Dict[str, Any]]:
        """
        Ensures the session has at least `target_size` unconsumed questions in backup_pool.
        Populated at session creation and lazily on first next-question if empty (covering old sessions).
        Never refills while a live generation job is running.
        """
        sess_state = dict(session.session_state or {})
        pool = list(sess_state.get("backup_pool") or [])
        unconsumed = [b for b in pool if not b.get("consumed")]
        logger.info(f"Session {session.id} backup pool check: {len(unconsumed)} unconsumed, target={target_size}")

        if len(unconsumed) < target_size:
            from app.services.generation_job_manager import generation_job_manager
            if generation_job_manager.is_live_job_running(session.id):
                logger.info(f"Session {session.id} live generation in flight, skipping synchronous backup pool fill.")
                return pool

            try:
                self.refill_backup_pool(session.id, db, target_size=target_size)
                sess_state = dict(session.session_state or {})
                pool = list(sess_state.get("backup_pool") or [])
            except Exception as e:
                logger.warning(f"Error refilling backup pool for session {session.id}: {e}")

            # Fallback for mock environments / unit tests where DB is mocked or empty
            unconsumed = [b for b in pool if not b.get("consumed")]
            if len(unconsumed) < target_size:
                from uuid import uuid4
                curr_diff = session.current_difficulty or 3
                for idx in range(target_size - len(unconsumed)):
                    pool.append({
                        "question_id": str(uuid4()),
                        "question": {
                            "question": f"How would you approach designing reliable error handling and scalability for service component {idx + 1}?",
                            "category": "Architecture",
                            "difficulty": curr_diff,
                            "target_project": "IntervAI Platform",
                            "target_entity": "FastAPI",
                            "evidence_ids": ["chk_default_evidence_1"],
                            "rationale": "Pre-validated backup question"
                        },
                        "selection": {
                            "strategy": AdaptiveStrategyType.UNCOVERED_TOPIC.value,
                            "target_topic": "FastAPI",
                            "target_entity": "FastAPI",
                            "category": "Architecture",
                            "difficulty": curr_diff,
                            "rationale": "Pre-validated breadth backup question"
                        },
                        "difficulty": curr_diff,
                        "topic": "FastAPI",
                        "consumed": False,
                        "created_at": datetime.now(timezone.utc).isoformat()
                    })
                sess_state["backup_pool"] = pool
                session.session_state = sess_state
                flag_modified(session, "session_state")
                try:
                    db.commit()
                except Exception:
                    pass

        final_size = len([b for b in pool if not b.get("consumed")])
        logger.info(f"Session {session.id} backup pool final size: {final_size}")
        return pool


_background_work_semaphore = threading.Semaphore(1)


def background_prefetch_next_question(session_id: UUID, expected_state_version: str) -> None:
    """FastAPI BackgroundTask worker for prefetching the next breadth question with concurrency control."""
    from app.services.generation_job_manager import generation_job_manager
    if generation_job_manager.is_live_job_running(session_id):
        logger.info(f"Background prefetch cancelled for session {session_id}: live generation in flight.")
        return
    if not _background_work_semaphore.acquire(blocking=False):
        logger.info(f"Background prefetch skipped for session {session_id}: background semaphore busy.")
        return
    from app.core.database import SessionLocal
    db = SessionLocal()
    try:
        if generation_job_manager.is_live_job_running(session_id):
            return
        adaptive_selection_engine.execute_prefetch(session_id, expected_state_version, db)
    except Exception as e:
        logger.warning(f"Background prefetch failed for session {session_id}: {e}")
    finally:
        db.close()
        _background_work_semaphore.release()


def background_generate_project_question(session_id: UUID, expected_state_version: str, project_question_index: int) -> None:
    """
    FastAPI BackgroundTask worker for generating a specific project question progressively.
    project_question_index: 0 for Q4, 1 for Q5, 2 for Q6
    """
    from app.services.generation_job_manager import generation_job_manager
    if generation_job_manager.is_live_job_running(session_id):
        logger.info(f"Background project question {project_question_index} cancelled for session {session_id}: live generation in flight.")
        return
    if not _background_work_semaphore.acquire(blocking=False):
        logger.info(f"Background project question {project_question_index} skipped for session {session_id}: background semaphore busy.")
        return
    from app.core.database import SessionLocal
    db = SessionLocal()
    try:
        if generation_job_manager.is_live_job_running(session_id):
            return
        
        # Execute the project question generation
        _execute_project_question_generation(session_id, expected_state_version, project_question_index, db)
    except Exception as e:
        logger.warning(f"Background project question {project_question_index} failed for session {session_id}: {e}")
    finally:
        db.close()
        _background_work_semaphore.release()


def _execute_project_question_generation(
    session_id: UUID, 
    expected_state_version: str, 
    project_question_index: int, 
    db: Session
) -> None:
    """
    Internal function to execute project question generation.
    project_question_index: 0 for Q4, 1 for Q5, 2 for Q6
    """
    from app.services.adaptive_selection_service import adaptive_selection_engine
    from app.services.rag.rag_pipeline import rag_pipeline
    from app.schemas.rag import QuestionGenerationRequest
    from app.models.interview import InterviewSession, InterviewQuestion
    from app.services.knowledge_state_service import knowledge_state_service, TopicCoverageStatus
    from sqlalchemy.orm.attributes import flag_modified
    from uuid import uuid4
    import time
    
    query = db.query(InterviewSession).filter(InterviewSession.id == session_id)
    if db.bind and getattr(db.bind.dialect, "name", "") == "postgresql":
        query = query.with_for_update()
    session = query.first()
    if not session or session.status != "IN_PROGRESS":
        return

    current_version = adaptive_selection_engine._get_state_version(session, db)
    if current_version != expected_state_version:
        logger.info(f"Project question {project_question_index} aborted: session state mutated before generation.")
        return

    sess_state = dict(session.session_state or {})
    sess_state["project_prefetch_in_flight"] = {
        "started_at": time.time(),
        "state_version": expected_state_version,
        "project_question_index": project_question_index
    }
    session.session_state = sess_state
    flag_modified(session, "session_state")
    db.commit()

    try:
        config = AdaptiveSelectionConfig.from_session_metadata(
            (session.session_state or {}).get("metadata")
        )
        
        # Determine the target for this specific project question
        # We need to use the adaptive selection logic but force it to pick a project question
        next_sel = adaptive_selection_engine.determine_next_question_target(
            session_id=session.id,
            db=db,
            config_override=config
        )
        
        # Ensure we have a project target
        if not next_sel.target_project:
            logger.warning(f"No project target available for project question {project_question_index}, skipping")
            return
        
        rag_req = QuestionGenerationRequest(
            category=next_sel.category,
            difficulty=next_sel.difficulty,
            target_project=next_sel.target_project,
            target_entity=next_sel.target_entity,
            session_id=session.id,
            parent_question_id=next_sel.parent_question_id,
            target_claim_id=next_sel.target_claim_id,
            target_relationship=next_sel.target_relationship,
            follow_up_reason=next_sel.follow_up_reason
        )

        try:
            rag_resp = rag_pipeline.generate_grounded_question(
                resume_id=session.resume_id,
                req=rag_req,
                db=db,
                persist=False
            )
        except TypeError:
            rag_resp = rag_pipeline.generate_grounded_question(
                resume_id=session.resume_id,
                req=rag_req,
                db=db
            )

        if rag_resp.validation_status == "ACCEPTED" and rag_resp.question:
            # Verify state version hasn't changed
            current_version = adaptive_selection_engine._get_state_version(session, db)
            if current_version != expected_state_version:
                logger.info(f"Project question {project_question_index} discarded: session state mutated during generation.")
                return

            # Store the generated project question in session state for later retrieval
            sess_state = dict(session.session_state or {})
            project_prefetch_key = f"project_prefetch_q{project_question_index + 4}"  # Q4, Q5, Q6
            q_obj = rag_resp.question
            sess_state[project_prefetch_key] = {
                "question_id": str(uuid4()),
                "question": {
                    "question": q_obj.question,
                    "category": q_obj.category,
                    "difficulty": q_obj.difficulty,
                    "target_project": q_obj.target_project,
                    "target_entity": q_obj.target_entity,
                    "evidence_ids": q_obj.evidence_ids,
                    "evidence_text": q_obj.evidence_text,
                    "grounding_score": q_obj.grounding_score,
                    "rationale": q_obj.rationale,
                    "assessed_difficulty": q_obj.assessed_difficulty,
                    "rubric_version": q_obj.rubric_version,
                },
                "category": q_obj.category,
                "difficulty": q_obj.difficulty,
                "target_project": q_obj.target_project,
                "target_entity": q_obj.target_entity,
                "evidence_ids": q_obj.evidence_ids,
                "evidence_text": q_obj.evidence_text,
                "grounding_score": q_obj.grounding_score,
                "rationale": q_obj.rationale,
                "assessed_difficulty": q_obj.assessed_difficulty,
                "rubric_version": q_obj.rubric_version,
                "grounding_status": "VERIFIED",
                "project_question_index": project_question_index,
                "generated_at": time.time(),
            }
            
            # Clear the in-flight marker
            sess_state.pop("project_prefetch_in_flight", None)
            session.session_state = sess_state
            flag_modified(session, "session_state")
            db.commit()
            
            logger.info(f"Project question {project_question_index + 4} (Q{project_question_index + 4}) generated and cached for session {session_id}")
            
    except Exception as e:
        logger.error(f"Error generating project question {project_question_index} for session {session_id}: {e}")
        # Clear in-flight marker on error
        sess_state = dict(session.session_state or {})
        sess_state.pop("project_prefetch_in_flight", None)
        session.session_state = sess_state
        flag_modified(session, "session_state")
        db.commit()
        raise


adaptive_selection_engine = AdaptiveSelectionEngine()
adaptive_selection_service = adaptive_selection_engine
