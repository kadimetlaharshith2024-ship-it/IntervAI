import asyncio
import time
import logging
from enum import Enum
from dataclasses import dataclass, field
from typing import Optional, Dict, Any, Tuple, Callable, Awaitable
from uuid import UUID

from app.core.config import settings

logger = logging.getLogger("app.services.generation_job_manager")

class GenerationJobStatus(str, Enum):
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"

@dataclass
class GenerationJob:
    job_id: str
    session_id: str
    state_version: str
    created_at: float = field(default_factory=time.time)
    status: GenerationJobStatus = GenerationJobStatus.IN_PROGRESS
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    event: asyncio.Event = field(default_factory=asyncio.Event)
    task: Optional[asyncio.Task] = None

class GenerationJobManager:
    """
    Phase 1.6 Single-Flight Generation Job Manager.
    - Exactly ONE generation job per (session_id, state_version).
    - Concurrent requests, polling, and rapid retries attach to the SAME job and never start a second one.
    - HTTP requests wait at most HTTP_WAIT_SECONDS (15s); if incomplete, returns PREPARING with job_id.
    - Dedicated status tracking and non-blocking event-driven synchronization.
    - Priority enforcement: live generation always has priority over background work.
    """
    def __init__(self):
        self._jobs: Dict[Tuple[str, str], GenerationJob] = {}
        self._jobs_by_id: Dict[str, GenerationJob] = {}
        self._lock = asyncio.Lock()
        self._background_refill_semaphore = asyncio.Semaphore(1)

    async def get_or_create_job(
        self,
        session_id: UUID,
        state_version: str,
        worker_fn: Callable[[UUID, str], Awaitable[Dict[str, Any]]]
    ) -> Tuple[GenerationJob, bool]:
        """
        Retrieves existing in-flight job for (session_id, state_version) or creates a new one.
        Returns: (job, created_flag)
        """
        s_id = str(session_id)
        key = (s_id, state_version)
        max_job_age_s = float(getattr(settings, "GENERATION_JOB_TIMEOUT_SECONDS", 45.0))

        async with self._lock:
            existing = self._jobs.get(key)
            if existing:
                age = time.time() - existing.created_at
                # If existing job is still running and hasn't timed out, return it
                if existing.status == GenerationJobStatus.IN_PROGRESS and age < max_job_age_s:
                    logger.info(f"Attached to in-flight generation job {existing.job_id} for session {s_id} (age: {age:.2f}s)")
                    return existing, False
                # If existing job completed recently (< 60s), return it
                elif existing.status == GenerationJobStatus.COMPLETED and age < 60.0:
                    logger.info(f"Reusing completed generation job {existing.job_id} for session {s_id}")
                    return existing, False

            # Create brand new job
            from uuid import uuid4
            job_id = f"job_{uuid4().hex[:12]}"
            job = GenerationJob(
                job_id=job_id,
                session_id=s_id,
                state_version=state_version,
                created_at=time.time(),
                status=GenerationJobStatus.IN_PROGRESS
            )
            self._jobs[key] = job
            self._jobs_by_id[job_id] = job

            # Spawn background execution task
            task = asyncio.create_task(self._run_job(job, session_id, state_version, worker_fn))
            job.task = task
            logger.info(f"Created new single-flight generation job {job_id} for session {s_id} (state_version: {state_version})")
            return job, True

    async def _run_job(
        self,
        job: GenerationJob,
        session_id: UUID,
        state_version: str,
        worker_fn: Callable[[UUID, str], Awaitable[Dict[str, Any]]]
    ) -> None:
        """Executes the generation worker under timeout control."""
        cap_seconds = float(getattr(settings, "GENERATION_JOB_TIMEOUT_SECONDS", 45.0))
        try:
            res = await asyncio.wait_for(
                worker_fn(session_id, state_version),
                timeout=cap_seconds
            )
            job.result = res
            job.status = GenerationJobStatus.COMPLETED
            logger.info(f"Generation job {job.job_id} completed successfully in {time.time() - job.created_at:.2f}s")
        except asyncio.TimeoutError:
            job.status = GenerationJobStatus.FAILED
            job.error = f"Generation job exceeded maximum cap of {cap_seconds}s."
            logger.warning(f"Generation job {job.job_id} timed out after {cap_seconds}s")
        except Exception as e:
            job.status = GenerationJobStatus.FAILED
            job.error = str(e)
            logger.error(f"Generation job {job.job_id} failed with error: {e}", exc_info=True)
        finally:
            job.event.set()

    async def wait_for_job(self, job_id: str, timeout_seconds: Optional[float] = None) -> Optional[Dict[str, Any]]:
        """
        Asynchronously waits for a job to finish up to timeout_seconds.
        If finished, returns job.result (or raises/returns error).
        If still running when timeout expires, returns None.
        """
        job = self._jobs_by_id.get(job_id)
        if not job:
            return None

        if job.status == GenerationJobStatus.COMPLETED:
            return job.result
        if job.status == GenerationJobStatus.FAILED:
            return job.result or {"status": "FAILED", "error": job.error}

        wait_s = timeout_seconds if timeout_seconds is not None else float(getattr(settings, "HTTP_WAIT_SECONDS", 15.0))
        try:
            await asyncio.wait_for(job.event.wait(), timeout=wait_s)
        except asyncio.TimeoutError:
            logger.info(f"HTTP wait window ({wait_s}s) elapsed while job {job_id} remains in-flight.")
            return None

        if job.status == GenerationJobStatus.COMPLETED:
            return job.result
        return job.result or {"status": "FAILED", "error": job.error}

    def get_job_status(self, job_id: str) -> Dict[str, Any]:
        """Returns metadata and current state for a job ID."""
        job = self._jobs_by_id.get(job_id)
        if not job:
            return {
                "job_id": job_id,
                "status": "NOT_FOUND",
                "message": f"Job {job_id} not found."
            }

        elapsed = round(time.time() - job.created_at, 1)
        return {
            "job_id": job.job_id,
            "session_id": job.session_id,
            "state_version": job.state_version,
            "status": job.status.value,
            "question": (job.result.model_dump(mode="json") if hasattr(job.result, "model_dump") else job.result) if job.status == GenerationJobStatus.COMPLETED else None,
            "error": job.error,
            "elapsed_seconds": elapsed
        }

    def is_live_job_running(self, session_id: UUID) -> bool:
        """Checks if a live generation job is currently running for this session."""
        s_id = str(session_id)
        for (job_sess, _), job in self._jobs.items():
            if job_sess == s_id and job.status == GenerationJobStatus.IN_PROGRESS:
                if time.time() - job.created_at < float(getattr(settings, "GENERATION_JOB_TIMEOUT_SECONDS", 45.0)):
                    return True
        return False

# Global singleton manager
generation_job_manager = GenerationJobManager()
