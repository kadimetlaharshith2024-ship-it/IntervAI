import time
import logging
from datetime import datetime, timezone
from typing import Optional, List, Any
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

from app.core.config import settings
from app.core.rate_limiter import rate_limit
from app.core.database import get_db
from app.core.deps import get_current_user_optional, verify_resume_access, verify_session_access
from app.models.user import User
from app.models.interview import InterviewAnswer, InterviewSession, InterviewQuestion
from app.schemas.evaluation import (
    AnswerSubmissionRequest,
    EvaluationResponseSchema,
    DimensionalScoresSchema,
    FeedbackBreakdownSchema,
    EvaluationMetadataSchema,
    SessionScorecardSchema,
    SessionProgressSchema,
)
from app.services.evaluation import answer_evaluator, scorecard_aggregator
from app.services.background_evaluation import (
    dispatch_session_evaluation,
    get_background_evaluation_pool,
    submit_background_evaluation,
    wait_for_session_evaluations,
)
from app.services.session_service import (
    compute_current_question_and_counts,
    group_answers_by_question,
    load_project_identifier_map,
    query_session_questions_ordered,
)

router = APIRouter()


def format_evaluation_response(answer: InterviewAnswer) -> EvaluationResponseSchema:
    scores = None
    feedback = None

    if answer.status == "EVALUATED":
        scores = DimensionalScoresSchema(
            technical_accuracy=answer.technical_accuracy_score if answer.technical_accuracy_score is not None else 0.0,
            conceptual_understanding=answer.conceptual_understanding_score if answer.conceptual_understanding_score is not None else 0.0,
            completeness=answer.completeness_score if answer.completeness_score is not None else 0.0,
            depth_and_specificity=answer.depth_score if answer.depth_score is not None else 0.0,
            practical_reasoning=answer.reasoning_score if answer.reasoning_score is not None else 0.0,
            evidence_alignment=answer.evidence_alignment_score if answer.evidence_alignment_score is not None else 0.0,
        )
        feedback = FeedbackBreakdownSchema(
            summary=answer.evaluation_feedback or "",
            strengths=answer.strengths or [],
            weaknesses=answer.weaknesses or [],
            missing_concepts=answer.missing_concepts or [],
            key_takeaways=answer.key_takeaways,
        )

    contra_data = getattr(answer, "contradiction_analysis", None)
    if contra_data is None and isinstance(answer.dimension_scores, dict):
        contra_data = answer.dimension_scores.get("_contradiction_analysis") or answer.dimension_scores.get("contradiction_analysis")

    stage_latencies = None
    if isinstance(answer.dimension_scores, dict):
        stage_latencies = answer.dimension_scores.get("_stage_latencies_ms")

    metadata = EvaluationMetadataSchema(
        provider=answer.evaluator_provider,
        model=answer.evaluator_model,
        rubric_version=answer.rubric_version or "v1.0",
        latency_ms=answer.evaluation_latency_ms,
        stage_latencies_ms=stage_latencies,
        contradiction_analysis=contra_data,
    )

    progress = None
    if answer.session:
        progress = SessionProgressSchema(
            completed_questions=answer.session.completed_questions,
            total_questions=answer.session.total_questions,
            session_overall_score=answer.session.overall_score,
        )

    return EvaluationResponseSchema(
        answer_id=answer.id,
        question_id=answer.question_id,
        session_id=answer.session_id,
        attempt_number=getattr(answer, "attempt_number", 1) or 1,
        candidate_answer=answer.candidate_answer,
        status=answer.status,
        overall_score=answer.overall_score,
        scores=scores,
        evaluation_confidence=answer.evaluation_confidence if answer.evaluation_confidence is not None else 1.0,
        feedback=feedback,
        evaluation_metadata=metadata,
        session_progress=progress,
        error_message=answer.error_message,
        created_at=answer.created_at or datetime.now(timezone.utc),
    )


@router.post(
    "/submit",
    response_model=EvaluationResponseSchema,
    dependencies=[Depends(rate_limit(settings.RATE_LIMIT_EVALUATION_PER_MIN, 60))]
)
def submit_and_evaluate_answer(
    request: AnswerSubmissionRequest,
    background_tasks: BackgroundTasks,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    """
    Submits a candidate answer for an interview question.
    Stores the answer immediately and returns without LLM evaluation.
    All scoring is deferred to a single batch job that runs when the interview 
    is completed (after Q6 or when POST /sessions/{id}/end is called).
    """
    if request.session_id:
        verify_session_access(session_id=request.session_id, db=db, current_user=current_user)

    question = db.query(InterviewQuestion).filter(InterviewQuestion.id == request.question_id).first()
    if not question:
        raise HTTPException(status_code=404, detail="Interview question not found.")
    verify_resume_access(resume_id=question.resume_id, db=db, current_user=current_user)
    if question.session_id and (not request.session_id or question.session_id != request.session_id):
        verify_session_access(session_id=question.session_id, db=db, current_user=current_user)

    session_id = request.session_id or question.session_id

    # Idempotent per (session, question): returning the existing answer prevents double-advance
    existing_answer = None
    if session_id is not None:
        existing_answer = (
            db.query(InterviewAnswer)
            .filter(
                InterviewAnswer.session_id == session_id,
                InterviewAnswer.question_id == request.question_id,
            )
            .order_by(InterviewAnswer.created_at.asc(), InterviewAnswer.id.asc())
            .first()
        )

    if existing_answer is not None:
        answer = existing_answer
        logger.info(
            f"Duplicate submit ignored (idempotent): session={session_id} q={request.question_id} answer={answer.id}"
        )
    else:
        if session_id is not None:
            session_row = db.query(InterviewSession).filter(InterviewSession.id == session_id).first()
            if session_row is not None and session_row.status in (
                "ENDED",
                "COMPLETED",
                "ABANDONED",
                "EVALUATING",
                "EVALUATION_FAILED",
            ):
                raise HTTPException(
                    status_code=400,
                    detail=f"Cannot submit answer: session is already {session_row.status}.",
                )
        answer = InterviewAnswer(
            question_id=request.question_id,
            session_id=session_id,
            candidate_answer=request.candidate_answer,
            status="PENDING",
            attempt_number=1,
        )
        db.add(answer)
        question.slot_status = "ANSWERED"
        try:
            db.commit()
            db.refresh(answer)
        except IntegrityError:
            db.rollback()
            existing_answer = (
                db.query(InterviewAnswer)
                .filter(
                    InterviewAnswer.session_id == session_id,
                    InterviewAnswer.question_id == request.question_id,
                )
                .first()
            )
            if existing_answer is None:
                raise
            answer = existing_answer
        logger.info(f"Answer submitted: session={session_id} q={request.question_id} answer={answer.id}")

    response = format_evaluation_response(answer)

    if session_id is not None:
        session = db.query(InterviewSession).filter(InterviewSession.id == session_id).first()
        if session is not None:
            questions = query_session_questions_ordered(db, session_id)
            answers = (
                db.query(InterviewAnswer)
                .filter(InterviewAnswer.session_id == session_id)
                .all()
            )
            answers_by_question = group_answers_by_question(answers)
            project_id_map = load_project_identifier_map(db, session.resume_id)
            next_question, answered_q, _, _ = compute_current_question_and_counts(
                session=session,
                questions=questions,
                answers_by_question=answers_by_question,
                project_id_map=project_id_map,
            )
            response.next_question = next_question
            response.answered_questions = answered_q
            response.interview_complete = len(questions) > 0 and answered_q >= len(questions)

    return response


def _format_routing_response(
    answer: InterviewAnswer,
    routing_result: Optional[Any],
    routing_ms: float
) -> EvaluationResponseSchema:
    """Format evaluation response with routing metadata."""
    from app.schemas.evaluation import EvaluationResponseSchema, EvaluationMetadataSchema
    # For now, use the existing format but the answer will have EVALUATION_IN_PROGRESS status
    return format_evaluation_response(answer)


@router.get("/question/{question_id}/history", response_model=List[EvaluationResponseSchema])
def get_question_attempt_history(
    question_id: UUID,
    session_id: Optional[UUID] = None,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    """
    Retrieves the chronological attempt history for a specific interview question and session.
    Returns attempts ordered chronologically by attempt_number and creation time.
    """
    question = db.query(InterviewQuestion).filter(InterviewQuestion.id == question_id).first()
    if not question:
        raise HTTPException(status_code=404, detail="Interview question not found.")
    verify_resume_access(resume_id=question.resume_id, db=db, current_user=current_user)

    if session_id is not None:
        verify_session_access(session_id=session_id, db=db, current_user=current_user)
        session = db.query(InterviewSession).filter(InterviewSession.id == session_id).first()
        if question.session_id is not None and question.session_id != session_id:
            raise HTTPException(
                status_code=400,
                detail="Interview question belongs to a different interview session."
            )
        if session.resume_id != question.resume_id:
            raise HTTPException(
                status_code=400,
                detail="Question does not belong to the candidate resume linked to this session."
            )
    elif question.session_id is not None:
        verify_session_access(session_id=question.session_id, db=db, current_user=current_user)

    query = db.query(InterviewAnswer).filter(InterviewAnswer.question_id == question_id)
    if session_id is not None:
        query = query.filter(InterviewAnswer.session_id == session_id)
    elif question.session_id is not None:
        query = query.filter(InterviewAnswer.session_id == question.session_id)
    else:
        query = query.filter(InterviewAnswer.session_id.is_(None))

    attempts = query.order_by(
        InterviewAnswer.attempt_number.asc(),
        InterviewAnswer.created_at.asc(),
        InterviewAnswer.id.asc()
    ).all()

    return [format_evaluation_response(ans) for ans in attempts]


@router.get("/session/{session_id}/scorecard", response_model=SessionScorecardSchema)
def get_session_scorecard(
    session_id: UUID,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    """
    Retrieves the session scorecard, category breakdowns, and per-answer evaluation statuses.
    Non-blocking so the UI can display live evaluation progress (n of m).
    """
    verify_session_access(session_id=session_id, db=db, current_user=current_user)
    session = db.query(InterviewSession).filter(InterviewSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Interview session not found.")
    if session.status not in ("EVALUATING", "EVALUATION_FAILED", "ABANDONED"):
        session = scorecard_aggregator.calculate_session_scorecard(db=db, session_id=session_id)
    return scorecard_aggregator.format_scorecard_response(session)


@router.post("/session/{session_id}/retry", response_model=SessionScorecardSchema)
def retry_session_evaluation(
    session_id: UUID,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    """Retries failed or pending answer evaluations for a session."""
    verify_session_access(session_id=session_id, db=db, current_user=current_user)
    session = db.query(InterviewSession).filter(InterviewSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Interview session not found.")
    if session.status == "COMPLETED":
        return scorecard_aggregator.format_scorecard_response(session)
    if session.status == "ABANDONED":
        raise HTTPException(
            status_code=400,
            detail="Cannot evaluate an ABANDONED session with fewer than the minimum answered questions.",
        )
    dispatch_session_evaluation(session_id=session_id, db=db)
    db.refresh(session)
    return scorecard_aggregator.format_scorecard_response(session)


@router.post("/session/{session_id}/recalculate", response_model=SessionScorecardSchema)
def recalculate_session_scorecard(
    session_id: UUID,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    """
    Recalculates progress counters, category averages, and overall score for an interview session.
    """
    verify_session_access(session_id=session_id, db=db, current_user=current_user)
    session = scorecard_aggregator.calculate_session_scorecard(db=db, session_id=session_id)
    return scorecard_aggregator.format_scorecard_response(session)


@router.get("/{answer_id}", response_model=EvaluationResponseSchema)
def get_evaluation(
    answer_id: UUID,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    """
    Retrieves an existing evaluation by its answer_id.
    """
    answer = db.query(InterviewAnswer).filter(InterviewAnswer.id == answer_id).first()
    if not answer:
        raise HTTPException(status_code=404, detail="Interview answer not found.")
    if answer.session_id:
        verify_session_access(session_id=answer.session_id, db=db, current_user=current_user)
    elif answer.question:
        verify_resume_access(resume_id=answer.question.resume_id, db=db, current_user=current_user)
    return format_evaluation_response(answer)

