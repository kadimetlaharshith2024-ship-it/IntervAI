from app.api.v1.endpoints.auth import router as auth_router
from app.api.v1.endpoints.resumes import router as resumes_router
from app.api.v1.endpoints.skills import router as skills_router
from app.api.v1.endpoints.relationships import router as relationships_router
from app.api.v1.endpoints.rag import router as rag_router
from app.api.v1.endpoints.evaluation import router as evaluation_router
from app.api.v1.endpoints.sessions import router as sessions_router
from app.api.v1.endpoints.question_bank import router as question_bank_router
from app.api.v1.endpoints.learning import router as learning_router
from app.api.v1.endpoints.admin import router as admin_router

__all__ = [
    "auth_router",
    "resumes_router", 
    "skills_router",
    "relationships_router",
    "rag_router",
    "evaluation_router",
    "sessions_router",
    "question_bank_router",
    "learning_router",
    "admin_router",
]