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

from sqlalchemy.orm import Session
from sqlalchemy import func

from app.models.interview import InterviewAnswer, InterviewSession, InterviewQuestion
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


def evaluate_session_batch(db: Session, session_id: UUID) -> Dict[str, Any]:
    """
    Evaluate ALL pending answers for a session in a single batch.
    This is called when the interview is completed (after Q6 or End Interview).
    Evaluates all PENDING answers sequentially and updates the scorecard.
    Returns a summary of the evaluation results.
    """
    from app.models.interview import InterviewAnswer, InterviewSession
    from app.services.evaluation.evaluator import answer_evaluator
    from app.services.evaluation.scorecard import scorecard_aggregator
    
    logger.info(f"Starting batch evaluation for session {session_id}")
    
    # Get all PENDING answers for this session
    pending_answers = db.query(InterviewAnswer).filter(
        InterviewAnswer.session_id == session_id,
        InterviewAnswer.status == "PENDING"
    ).order_by(InterviewAnswer.attempt_number, InterviewAnswer.created_at).all()
    
    if not pending_answers:
        logger.info(f"No pending answers for session {session_id}")
        return {"evaluated": 0, "failed": 0, "skipped": 0}
    
    evaluated = 0
    failed = 0
    
    for answer in pending_answers:
        question = db.query(InterviewQuestion).filter(InterviewQuestion.id == answer.question_id).first()
        if not question:
            logger.warning(f"Question not found for answer {answer.id}")
            failed += 1
            answer.status = "FAILED"
            answer.error_message = "Question not found"
            continue
        
        try:
            # Run full evaluation
            result = answer_evaluator.evaluate(
                question={
                    "question": question.question_text,
                    "expected_concepts": question.expected_concepts or [],
                    "key_points": question.expected_concepts or [],
                    "evaluation_rubric": {},
                    "difficulty": question.difficulty,
                    "category": question.category,
                },
                answer=answer.candidate_answer or ""
            )
            
            # Update answer with evaluation results
            answer.status = "EVALUATED"
            answer.overall_score = result.score
            answer.key_points_covered = result.key_points_covered
            answer.key_points_missed = result.key_points_missed
            answer.missing_concepts = result.missing_concepts
            answer.weaknesses = result.weaknesses
            answer.evaluation_feedback = result.feedback
            answer.evaluated_at = datetime.now(timezone.utc)
            answer.latency_ms = result.latency_ms
            
            evaluated += 1
            logger.info(f"Evaluated answer {answer.id}: score={result.score}")
            
        except Exception as e:
            logger.error(f"Evaluation failed for answer {answer.id}: {e}")
            answer.status = "FAILED"
            answer.error_message = str(e)
            failed += 1
        
        db.commit()
    
    # Recalculate scorecard for the session
    try:
        from app.services.evaluation.scorecard import scorecard_aggregator
        scorecard_aggregator.calculate_session_scorecard(db, session_id)
        logger.info(f"Scorecard recalculated for session {session_id}")
    except Exception as e:
        logger.error(f"Failed to recalculate scorecard for session {session_id}: {e}")
    
    logger.info(f"Batch evaluation complete for session {session_id}: evaluated={evaluated}, failed={failed}")
    
    return {
        "evaluated": evaluated,
        "failed": failed,
        "total": len(pending_answers)
    }


def shutdown_background_evaluation_pool(wait: bool = True) -> None:
    """Shutdown the global background evaluation pool."""
    global _background_eval_pool
    if _background_eval_pool:
        _background_eval_pool.shutdown(wait=wait)
        _background_eval_pool = None
