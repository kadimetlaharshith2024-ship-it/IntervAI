from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
import signal
import sys
import asyncio
import uuid
import logging
import subprocess
import os
from app.core.config import settings
from app.api.v1.endpoints import (
    auth_router,
    resumes_router,
    skills_router,
    relationships_router,
    rag_router,
    evaluation_router,
    sessions_router,
    question_bank_router,
    learning_router,
    admin_router,
)

# Global flag for shutdown
_shutdown_requested = False


def _signal_handler(signum, frame):
    global _shutdown_requested
    logging.getLogger(__name__).info(f"Received signal {signum}, initiating graceful shutdown...")
    _shutdown_requested = True


# Register signal handlers
signal.signal(signal.SIGINT, _signal_handler)
signal.signal(signal.SIGTERM, _signal_handler)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _shutdown_requested
    settings.validate_startup_configuration()
    # Task 5: Warm FastEmbed and spaCy models at startup to eliminate runtime latency
    try:
        from app.services.rag.embedding_service import embedding_service
        embedding_service.embed_texts(["warmup"])
    except Exception as emb_err:
        import logging
        logging.getLogger(__name__).warning(f"FastEmbed warmup warning: {emb_err}")

    try:
        import spacy
        nlp = spacy.load("en_core_web_sm")
        _ = nlp("warmup")
    except Exception as spacy_err:
        import logging
        logging.getLogger(__name__).warning(f"spaCy warmup warning: {spacy_err}")

    # Startup Recovery: Recover InterviewQuestion slots stuck in GENERATING state
    try:
        from app.core.database import SessionLocal
        from app.services.slot_state_machine import recover_stuck_generating
        from app.models.interview import InterviewSession
        db = SessionLocal()
        try:
            # Find all sessions that are IN_PROGRESS
            active_sessions = db.query(InterviewSession).filter(
                InterviewSession.status == "IN_PROGRESS"
            ).all()
            
            total_recovered = 0
            for session in active_sessions:
                recovered = recover_stuck_generating(db, session.id)
                total_recovered += recovered
            
            if total_recovered > 0:
                import logging
                logging.getLogger(__name__).info(f"Startup recovery: reset {total_recovered} stuck GENERATING slots to PENDING")

            from app.services.learning.task_generator import recover_stuck_learning_tasks
            recovered_tasks = recover_stuck_learning_tasks(db)
            if recovered_tasks > 0:
                import logging
                logging.getLogger(__name__).info(f"Startup recovery: reset {recovered_tasks} stuck learning tasks")
        finally:
            db.close()
    except Exception as recovery_err:
        import logging
        logging.getLogger(__name__).warning(f"Startup recovery warning: {recovery_err}")

    # Start background evaluation pool
    try:
        from app.services.background_evaluation import get_background_evaluation_pool
        get_background_evaluation_pool()
        import logging
        logging.getLogger(__name__).info("Background evaluation pool started")
    except Exception as pool_err:
        import logging
        logging.getLogger(__name__).warning(f"Background evaluation pool startup warning: {pool_err}")

    # Start abandoned session cleanup task
    _abandonment_task = None
    async def run_abandonment_check():
        while not _shutdown_requested:
            try:
                from app.services.session_service import schedule_abandonment_check
                count = schedule_abandonment_check()
                if count > 0:
                    import logging
                    logging.getLogger(__name__).info(f"Abandonment check: marked {count} sessions as ABANDONED")
            except Exception as e:
                import logging
                logging.getLogger(__name__).warning(f"Abandonment check warning: {e}")
            # Wait for next check interval
            import asyncio
            from app.core.config import settings
            try:
                await asyncio.sleep(settings.SESSION_ABANDONMENT_CHECK_INTERVAL_MINUTES * 60)
            except asyncio.CancelledError:
                break

    _abandonment_task = asyncio.create_task(run_abandonment_check())
    import logging
    logging.getLogger(__name__).info("Abandoned session cleanup task started")

    yield

    # Graceful Shutdown
    import logging
    logger = logging.getLogger(__name__)
    logger.info("Graceful shutdown initiated...")
    _shutdown_requested = True
    
    # 1. Stop accepting new work - set shutdown flag
    # The signal handler already sets this
    
    # 2. Shutdown background evaluation pool (wait for in-flight evaluations)
    try:
        from app.services.background_evaluation import shutdown_background_evaluation_pool
        shutdown_background_evaluation_pool(wait=True)
        logger.info("Background evaluation pool shutdown complete")
    except Exception as e:
        logger.warning(f"Background evaluation pool shutdown warning: {e}")
    
    # 3. Shutdown project question generation pool & learning upgrade pool
    try:
        from app.services.session_service import shutdown_session_service_pools
        shutdown_session_service_pools()
        logger.info("Session service pools shutdown complete")
    except Exception as e:
        logger.warning(f"Session service pools shutdown warning: {e}")

    try:
        from app.services.learning.task_generator import shutdown_learning_pools
        shutdown_learning_pools(wait=True)
        logger.info("Learning worker pool shutdown complete")
    except Exception as e:
        logger.warning(f"Learning worker pool shutdown warning: {e}")
    
    # 4. Cancel abandoned session cleanup task
    if _abandonment_task is not None:
        _abandonment_task.cancel()
        try:
            await _abandonment_task
        except asyncio.CancelledError:
            pass
        logger.info("Abandoned session cleanup task cancelled")

    # 5. Persist any in-flight InterviewQuestion slots to PENDING for recovery
    try:
        from app.core.database import SessionLocal
        from app.models.interview import InterviewQuestion, InterviewSession
        from app.services.slot_state_machine import SlotStatus
        db = SessionLocal()
        try:
            # Find all IN_PROGRESS sessions
            active_sessions = db.query(InterviewSession).filter(
                InterviewSession.status == "IN_PROGRESS"
            ).all()
            
            total_persisted = 0
            for session in active_sessions:
                # Find questions in GENERATING state and mark as PENDING for recovery
                stuck_questions = db.query(InterviewQuestion).filter(
                    InterviewQuestion.session_id == session.id,
                    InterviewQuestion.slot_status == SlotStatus.GENERATING.value
                ).all()
                
                for q in stuck_questions:
                    q.slot_status = SlotStatus.PENDING.value
                    q.generation_error = "Graceful shutdown: persisted for recovery"
                    total_persisted += 1
                
                # Also persist PENDING questions that were being generated
                pending_questions = db.query(InterviewQuestion).filter(
                    InterviewQuestion.session_id == session.id,
                    InterviewQuestion.slot_status == SlotStatus.PENDING.value,
                    InterviewQuestion.generation_error.isnot(None)
                ).all()
                
                for q in pending_questions:
                    # Keep as PENDING but clear error for clean retry
                    q.generation_error = None
                    total_persisted += 1
            
            if total_persisted > 0:
                db.commit()
                logger.info(f"Graceful shutdown: persisted {total_persisted} in-flight slots to PENDING for recovery")
        finally:
            db.close()
    except Exception as e:
        logger.warning(f"Graceful shutdown slot persistence warning: {e}")
    
    logger.info("Graceful shutdown complete")

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
    allow_headers=["*"],
    expose_headers=["*"],
)

# API Routers
app.include_router(auth_router, prefix=f"{settings.API_V1_STR}/auth", tags=["Authentication"])
app.include_router(resumes_router, prefix=f"{settings.API_V1_STR}/resumes", tags=["Resumes"])
app.include_router(skills_router, prefix=f"{settings.API_V1_STR}/skills", tags=["Skills & Entities"])
app.include_router(relationships_router, prefix=f"{settings.API_V1_STR}/relationships", tags=["Relationships"])
app.include_router(rag_router, prefix=f"{settings.API_V1_STR}/rag", tags=["RAG & Question Generation"])
app.include_router(evaluation_router, prefix=f"{settings.API_V1_STR}/evaluation", tags=["Answer Evaluation"])
app.include_router(sessions_router, prefix=f"{settings.API_V1_STR}/sessions", tags=["Interview Sessions"])
app.include_router(question_bank_router, prefix=f"{settings.API_V1_STR}/question-bank", tags=["Question Bank"])
app.include_router(learning_router, prefix=f"{settings.API_V1_STR}/learning", tags=["Personalised Learning"])
app.include_router(admin_router, prefix=f"{settings.API_V1_STR}/admin", tags=["Admin Analytics & Shortlisting"])

# Serve merch images and 360 videos from /rewards so new files (e.g. hoodie_360.mp4) work without rebuilds
_rewards_dir = (
    settings.REWARDS_DIR.strip()
    if getattr(settings, "REWARDS_DIR", "").strip()
    else os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "rewards"))
)
if os.path.isdir(_rewards_dir):
    app.mount("/rewards", StaticFiles(directory=_rewards_dir), name="rewards")

# Global exception handler to ensure CORS headers on all error responses
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Ensure CORS headers are present on all error responses."""
    request_id = str(uuid.uuid4())[:8]
    logger = logging.getLogger(__name__)
    
    if isinstance(exc, HTTPException):
        logger.warning(f"HTTP {exc.status_code} [{request_id}]: {exc.detail} - {request.method} {request.url}")
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail, "request_id": request_id},
            headers=exc.headers or {}
        )
    
    # Unhandled exception - log and return 500 with CORS headers
    logger.error(f"Unhandled exception [{request_id}]: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "request_id": request_id},
        headers={
            "access-control-allow-origin": request.headers.get("origin", "") if request.headers.get("origin", "") in settings.CORS_ORIGINS else "",
            "access-control-allow-credentials": "true",
        }
    )


# Also handle HTTPException explicitly to ensure CORS headers
@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    """Ensure CORS headers on HTTPException responses."""
    request_id = str(uuid.uuid4())[:8]
    logger = logging.getLogger(__name__)
    logger.warning(f"HTTP {exc.status_code} [{request_id}]: {exc.detail} - {request.method} {request.url}")
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "request_id": request_id},
        headers=exc.headers or {}
    )


@app.get("/api/health")
def health_check():
    return {"status": "ok", "service": settings.PROJECT_NAME}


_STARTUP_BUILD_TIME = os.environ.get("BUILD_TIMESTAMP", "unknown")
try:
    _ver_res = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        cwd=os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    )
    _STARTUP_COMMIT_HASH = _ver_res.stdout.strip()[:8] if _ver_res.returncode == 0 else "unknown"
except Exception:
    _STARTUP_COMMIT_HASH = "unknown"


@app.get("/api/version")
def version():
    """Return the git commit hash captured when this backend process started."""
    return {"commit_hash": _STARTUP_COMMIT_HASH, "build_time": _STARTUP_BUILD_TIME}