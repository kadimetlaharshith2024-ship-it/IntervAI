"""
Full Background Evaluation Service

Runs detailed answer evaluation on a separate bounded thread pool.
Never blocks the interview - the final scorecard waits for evaluations in flight.
"""
import logging
import time
from concurrent.futures import ThreadPoolExecutor, Future, as_completed
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any, Callable
from uuid import UUID
from datetime import datetime, timezone
from threading import Lock
from queue import Queue, Empty

from collections import defaultdict
from sqlalchemy import func, update
from sqlalchemy.orm import Session

from app.models.interview import InterviewAnswer, InterviewSession, InterviewQuestion
from app.models.learning import UserWeakness
from app.services.evaluation.evaluator import answer_evaluator
from app.services.evaluation.scorecard import scorecard_aggregator
from app.core.config import settings

logger = logging.getLogger(__name__)


@dataclass
class EvaluationJob:
    """A background evaluation job."""
    answer_id: UUID
    session_id: UUID
    question_id: UUID
    candidate_answer: str
    submitted_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    future: Optional[Future] = None
    status: str = "PENDING"  # PENDING, RUNNING, COMPLETED, FAILED
    result: Optional[InterviewAnswer] = None
    error: Optional[str] = None


class BackgroundEvaluationPool:
    """
    Bounded thread pool for full answer evaluations.
    
    Features:
    - Configurable max workers (separate from project generation pool)
    - Job queue with backpressure
    - Graceful shutdown with job completion
    - Scorecard waits for in-flight evaluations
    - Structured logging with timings
    """
    
    def __init__(
        self, 
        max_workers: int = 3,
        queue_size: int = 50,
        shutdown_timeout: float = 30.0
    ):
        self.max_workers = max_workers
        self.queue_size = queue_size
        self.shutdown_timeout = shutdown_timeout
        
        self._executor: Optional[ThreadPoolExecutor] = None
        self._job_queue: Queue = Queue(maxsize=queue_size)
        self._jobs: Dict[UUID, EvaluationJob] = {}
        self._jobs_lock = Lock()
        self._shutdown = False
        self._shutdown_event = None
        
    def start(self):
        """Start the thread pool."""
        if self._executor is not None:
            return
        self._executor = ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="bg-eval")
        self._shutdown = False
        logger.info(f"Background evaluation pool started with {self.max_workers} workers")
    
    def submit_evaluation(
        self,
        db_factory: Callable[[], Session],
        answer_id: UUID,
        session_id: UUID,
        question_id: UUID,
        candidate_answer: str
    ) -> EvaluationJob:
        """Submit an answer for background evaluation."""
        if self._shutdown:
            raise RuntimeError("Evaluation pool is shutting down")
        
        job = EvaluationJob(
            answer_id=answer_id,
            session_id=session_id,
            question_id=question_id,
            candidate_answer=candidate_answer
        )
        
        with self._jobs_lock:
            self._jobs[answer_id] = job
        
        # Submit to executor
        future = self._executor.submit(self._run_evaluation, db_factory, job)
        job.future = future
        job.status = "RUNNING"
        
        logger.info(f"Submitted background evaluation for answer {answer_id} (session {session_id})")
        return job
    
    def _run_evaluation(self, db_factory: Callable[[], Session], job: EvaluationJob) -> InterviewAnswer:
        """Run the full evaluation in background."""
        db = db_factory()
        try:
            t_start = time.perf_counter()
            
            # Get the answer record
            answer = db.query(InterviewAnswer).filter(InterviewAnswer.id == job.answer_id).first()
            if not answer:
                raise ValueError(f"Answer {job.answer_id} not found")
            
            # Run full evaluation
            evaluated_answer = answer_evaluator.evaluate_answer(
                db=db,
                question_id=job.question_id,
                candidate_answer=job.candidate_answer,
                session_id=job.session_id,
                background_tasks=None  # No background tasks in background pool
            )
            
            elapsed_ms = round((time.perf_counter() - t_start) * 1000, 2)
            
            # Update scorecard
            if evaluated_answer.session_id:
                try:
                    scorecard_aggregator.calculate_session_scorecard(db, evaluated_answer.session_id)
                except Exception as e:
                    logger.warning(f"Failed to update scorecard for session {evaluated_answer.session_id}: {e}")
            
            job.status = "COMPLETED"
            job.result = evaluated_answer
            logger.info(f"Background evaluation completed for answer {job.answer_id} in {elapsed_ms}ms (score={evaluated_answer.overall_score})")
            
            return evaluated_answer
            
        except Exception as e:
            job.status = "FAILED"
            job.error = str(e)
            logger.error(f"Background evaluation failed for answer {job.answer_id}: {e}", exc_info=True)
            
            # Mark answer as failed
            try:
                answer = db.query(InterviewAnswer).filter(InterviewAnswer.id == job.answer_id).first()
                if answer:
                    answer.status = "FAILED"
                    answer.error_message = str(e)
                    db.commit()
            except Exception as commit_e:
                logger.error(f"Failed to mark answer as failed: {commit_e}")
            raise
        finally:
            db.close()
    
    def wait_for_evaluation(self, answer_id: UUID, timeout: Optional[float] = None) -> Optional[InterviewAnswer]:
        """Wait for a specific evaluation to complete."""
        with self._jobs_lock:
            job = self._jobs.get(answer_id)
        
        if not job:
            return None
        
        if job.future:
            try:
                result = job.future.result(timeout=timeout)
                return result
            except Exception as e:
                logger.error(f"Error waiting for evaluation {answer_id}: {e}")
                return job.result
        
        return job.result
    
    def wait_for_session_evaluations(self, session_id: UUID, timeout: float = 60.0) -> List[InterviewAnswer]:
        """Wait for all evaluations for a session to complete."""
        with self._jobs_lock:
            session_jobs = [
                job for job in self._jobs.values()
                if job.session_id == session_id and job.status in ["PENDING", "RUNNING"]
            ]
        
        if not session_jobs:
            return []
        
        results = []
        start_time = time.perf_counter()
        
        for job in session_jobs:
            remaining = timeout - (time.perf_counter() - start_time)
            if remaining <= 0:
                logger.warning(f"Timeout waiting for session {session_id} evaluations")
                break
            
            if job.future:
                try:
                    result = job.future.result(timeout=remaining)
                    results.append(result)
                except Exception as e:
                    logger.error(f"Evaluation failed for answer {job.answer_id}: {e}")
        
        return results
    
    def get_job_status(self, answer_id: UUID) -> Optional[str]:
        """Get the status of an evaluation job."""
        with self._jobs_lock:
            job = self._jobs.get(answer_id)
        return job.status if job else None
    
    def get_pending_count(self) -> int:
        """Get count of pending/running evaluations."""
        with self._jobs_lock:
            return sum(1 for j in self._jobs.values() if j.status in ["PENDING", "RUNNING"])
    
    def shutdown(self, wait: bool = True) -> None:
        """Gracefully shutdown the pool."""
        logger.info("Shutting down background evaluation pool...")
        self._shutdown = True
        
        if self._executor:
            if wait:
                # Wait for running jobs to complete
                with self._jobs_lock:
                    running_jobs = [j for j in self._jobs.values() if j.status == "RUNNING"]
                
                for job in running_jobs:
                    if job.future:
                        try:
                            job.future.result(timeout=self.shutdown_timeout)
                        except Exception as e:
                            logger.warning(f"Job {job.answer_id} did not complete in time: {e}")
            
            self._executor.shutdown(wait=wait)
            self._executor = None
        
        logger.info("Background evaluation pool shutdown complete")


# Global instance
_background_eval_pool: Optional[BackgroundEvaluationPool] = None


def get_background_evaluation_pool() -> BackgroundEvaluationPool:
    """Get or create the global background evaluation pool."""
    global _background_eval_pool
    if _background_eval_pool is None:
        max_workers = getattr(settings, "BACKGROUND_EVAL_MAX_WORKERS", 3)
        _background_eval_pool = BackgroundEvaluationPool(max_workers=max_workers)
        _background_eval_pool.start()
    return _background_eval_pool


def submit_background_evaluation(
    db_factory: Callable[[], Session],
    answer_id: UUID,
    session_id: UUID,
    question_id: UUID,
    candidate_answer: str
) -> EvaluationJob:
    """Convenience function to submit a background evaluation."""
    pool = get_background_evaluation_pool()
    return pool.submit_evaluation(db_factory, answer_id, session_id, question_id, candidate_answer)


def wait_for_session_evaluations(session_id: UUID, timeout: float = 60.0) -> List[InterviewAnswer]:
    """Wait for all session evaluations to complete."""
    pool = get_background_evaluation_pool()
    return pool.wait_for_session_evaluations(session_id, timeout)


def _select_latest_answers_per_question(db: Session, session_id: UUID) -> List[InterviewAnswer]:
    answers = (
        db.query(InterviewAnswer)
        .filter(InterviewAnswer.session_id == session_id)
        .all()
    )
    by_question: Dict[UUID, List[InterviewAnswer]] = defaultdict(list)
    for answer in answers:
        by_question[answer.question_id].append(answer)

    latest: List[InterviewAnswer] = []
    for q_answers in by_question.values():
        sorted_answers = sorted(
            q_answers,
            key=lambda a: (
                getattr(a, "attempt_number", 0) or 0,
                a.created_at or datetime.min,
                str(a.id),
            ),
            reverse=True,
        )
        latest.append(sorted_answers[0])
    return latest


def _evaluate_one_answer_with_retries(
    db_factory: Callable[[], Session],
    session_id: UUID,
    answer_id: UUID,
    question_id: UUID,
    candidate_answer: str,
    max_retries: int,
    base_backoff_s: float,
    provider_override: Optional[Any] = None,
) -> Dict[str, Any]:
    """Evaluate a single answer row in place using its own SQLAlchemy session."""
    last_error = "Unknown evaluation error"

    for attempt in range(max_retries + 1):
        worker_db = db_factory()
        try:
            answer = worker_db.query(InterviewAnswer).filter(InterviewAnswer.id == answer_id).first()
            if answer is None:
                return {"answer_id": str(answer_id), "status": "FAILED", "error": "Answer not found"}

            if answer.status == "EVALUATED" and answer.overall_score is not None:
                return {"answer_id": str(answer_id), "status": "SKIPPED", "score": answer.overall_score}

            evaluated = answer_evaluator.evaluate_answer(
                db=worker_db,
                question_id=question_id,
                candidate_answer=candidate_answer,
                session_id=session_id,
                provider_override=provider_override,
                existing_answer=answer,
                auto_update_session=False,
            )
            if evaluated.status == "EVALUATED" and evaluated.overall_score is not None:
                return {"answer_id": str(answer_id), "status": "EVALUATED", "score": evaluated.overall_score}

            last_error = evaluated.error_message or "Evaluation did not produce a score"
        except Exception as exc:
            worker_db.rollback()
            last_error = str(exc)
            logger.warning(
                f"Evaluation attempt {attempt + 1}/{max_retries + 1} failed for answer {answer_id}: {last_error}"
            )
        finally:
            worker_db.close()

        if attempt < max_retries:
            delay = base_backoff_s * (2 ** attempt)
            if delay > 0:
                time.sleep(delay)

    # Record final failure after retries are exhausted so the UI can show why and offer Retry
    worker_db = db_factory()
    try:
        answer = worker_db.query(InterviewAnswer).filter(InterviewAnswer.id == answer_id).first()
        if answer is not None and answer.status != "EVALUATED":
            answer.status = "FAILED"
            answer.error_message = last_error[:1000]
            worker_db.commit()
    finally:
        worker_db.close()

    return {"answer_id": str(answer_id), "status": "FAILED", "error": last_error}


def evaluate_session_batch(
    db: Session,
    session_id: UUID,
    db_factory: Optional[Callable[[], Session]] = None,
    provider_override: Optional[Any] = None,
    max_retries: Optional[int] = None,
    base_backoff_s: Optional[float] = None,
) -> Dict[str, Any]:
    """Evaluate all latest unanswered/failed answers for a session in parallel.

    Idempotent and resumable: skips answers already marked EVALUATED.
    Updates session status to COMPLETED (+ level update once) if all succeed,
    or EVALUATION_FAILED (no level update) if any answer still fails after retries.
    """
    from app.core.database import SessionLocal

    session_factory = db_factory or SessionLocal
    retries = settings.EVAL_MAX_RETRIES if max_retries is None else max_retries
    backoff_s = settings.EVAL_RETRY_BACKOFF_SECONDS if base_backoff_s is None else base_backoff_s
    max_workers = max(1, getattr(settings, "BACKGROUND_EVAL_MAX_WORKERS", 3))

    logger.info(f"Starting parallel batch evaluation for session {session_id}")
    latest_answers = _select_latest_answers_per_question(db, session_id)
    if not latest_answers:
        return {"evaluated": 0, "failed": 0, "skipped": 0, "total": 0}

    to_evaluate = []
    skipped = 0
    for answer in latest_answers:
        if answer.status == "EVALUATED" and answer.overall_score is not None:
            skipped += 1
            continue
        to_evaluate.append((answer.id, answer.question_id, answer.candidate_answer or ""))

    evaluated = 0
    failed = 0

    if to_evaluate:
        worker_count = min(max_workers, len(to_evaluate))
        with ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="session-eval") as pool:
            futures = [
                pool.submit(
                    _evaluate_one_answer_with_retries,
                    session_factory,
                    session_id,
                    ans_id,
                    q_id,
                    ans_text,
                    retries,
                    backoff_s,
                    provider_override,
                )
                for ans_id, q_id, ans_text in to_evaluate
            ]
            for fut in as_completed(futures):
                outcome = fut.result()
                if outcome["status"] == "EVALUATED":
                    evaluated += 1
                elif outcome["status"] == "SKIPPED":
                    skipped += 1
                else:
                    failed += 1

    # Re-aggregate scorecard and knowledge state once after parallel workers finish
    db.expire_all()
    scorecard_aggregator.calculate_session_scorecard(db, session_id)
    session = db.query(InterviewSession).filter(InterviewSession.id == session_id).first()

    if session is not None:
        if failed == 0 and (evaluated + skipped) == len(latest_answers):
            session.status = "COMPLETED"
            if not session.completed_at:
                session.completed_at = datetime.now(timezone.utc)
        else:
            session.status = "EVALUATION_FAILED"
        db.commit()
        db.refresh(session)

        try:
            from app.services.knowledge_state_service import knowledge_state_service
            knowledge_state_service.reconcile_knowledge_state(session_id, db)
        except Exception as ks_err:
            logger.warning(f"Failed to reconcile knowledge state for session {session_id}: {ks_err}")

        if session.status == "COMPLETED" and session.user_id:
            try:
                from app.services.user_skill_level_service import get_user_skill_level_service
                level_result = get_user_skill_level_service(db).update_levels_from_session(session_id)
                logger.info(f"Level update for session {session_id}: {level_result}")
            except Exception as lvl_err:
                logger.warning(f"Failed to update skill levels for session {session_id}: {lvl_err}")

            try:
                from app.services.learning.weakness_service import get_weakness_service
                from app.services.learning.achievement_service import get_achievement_service
                from app.services.learning.plan_service import get_plan_service

                weakness_result = get_weakness_service(db).extract_and_upsert_from_session(session_id)
                logger.info(f"Weakness extraction for session {session_id}: {weakness_result}")
                achievement_result = get_achievement_service(db).evaluate_improvements_for_session(session_id)
                logger.info(f"Improvement achievement check for session {session_id}: {achievement_result}")
                # Refresh plan if any weakness was created, updated, improved, or remains unqueued
                should_refresh = (
                    weakness_result.get("created", 0) > 0
                    or weakness_result.get("updated", 0) > 0
                    or weakness_result.get("improved", 0) > 0
                    or db.query(UserWeakness)
                    .filter(
                        UserWeakness.user_id == session.user_id,
                        UserWeakness.status.in_(["OPEN", "IN_PROGRESS"]),
                    )
                    .count()
                    > 0
                )
                if should_refresh:
                    plan_result = get_plan_service(db).build_or_refresh_plan(session.user_id)
                    logger.info(f"Learning plan refresh for user {session.user_id}: {plan_result}")
            except Exception as wk_err:
                logger.warning(f"Failed to extract weaknesses or refresh learning plan for session {session_id}: {wk_err}")

    logger.info(
        f"Batch evaluation complete for session {session_id}: "
        f"evaluated={evaluated}, skipped={skipped}, failed={failed}"
    )
    return {
        "evaluated": evaluated,
        "skipped": skipped,
        "failed": failed,
        "total": len(latest_answers),
        "status": session.status if session is not None else "UNKNOWN",
    }


_session_eval_lock = Lock()
_session_eval_pool: Optional[ThreadPoolExecutor] = None


def _get_session_eval_pool() -> ThreadPoolExecutor:
    global _session_eval_pool
    with _session_eval_lock:
        if _session_eval_pool is None:
            workers = max(1, getattr(settings, "BACKGROUND_EVAL_MAX_WORKERS", 3))
            _session_eval_pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="session-batch-eval")
        return _session_eval_pool


def dispatch_session_evaluation(
    session_id: UUID,
    db: Session,
    db_factory: Optional[Callable[[], Session]] = None,
) -> bool:
    """Atomically transition a session to EVALUATING and dispatch one background job."""
    from app.core.database import SessionLocal

    session_factory = db_factory or SessionLocal
    result = db.execute(
        update(InterviewSession)
        .where(
            InterviewSession.id == session_id,
            InterviewSession.status.in_(["IN_PROGRESS", "EVALUATION_FAILED", "ENDED"]),
        )
        .values(status="EVALUATING")
    )
    db.commit()

    if result.rowcount == 0:
        return False

    def _run_batch() -> None:
        coord_db = session_factory()
        try:
            evaluate_session_batch(coord_db, session_id, db_factory=session_factory)
        except Exception as exc:
            logger.error(f"Unhandled error in background batch eval for session {session_id}: {exc}", exc_info=True)
            coord_db.rollback()
            sess = coord_db.query(InterviewSession).filter(InterviewSession.id == session_id).first()
            if sess is not None and sess.status == "EVALUATING":
                sess.status = "EVALUATION_FAILED"
                coord_db.commit()
        finally:
            coord_db.close()

    _get_session_eval_pool().submit(_run_batch)
    return True


def shutdown_background_evaluation_pool(wait: bool = True) -> None:
    """Shutdown the global background evaluation pools."""
    global _background_eval_pool, _session_eval_pool
    if _background_eval_pool:
        _background_eval_pool.shutdown(wait=wait)
        _background_eval_pool = None
    with _session_eval_lock:
        if _session_eval_pool is not None:
            _session_eval_pool.shutdown(wait=wait)
            _session_eval_pool = None
