from typing import List, Optional
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from sqlalchemy.orm import Session

from app.core.deps import get_db, get_current_user
from app.models.user import User
from app.schemas.question_bank import (
    QuestionBankQuestionCreate,
    QuestionBankQuestionUpdate,
    QuestionBankQuestionResponse,
    QuestionBankImportRequest,
    QuestionBankImportResponse,
    QuestionBankCoverageSummary,
    QuestionBankSelectionRequest,
    QuestionBankSelectionResult,
    QuestionBankCoverageReport,
)
from app.services.question_bank_service import question_bank_service

router = APIRouter(prefix="/question-bank", tags=["Question Bank"])


@router.post("/questions", response_model=QuestionBankQuestionResponse, status_code=201)
def create_question(
    data: QuestionBankQuestionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Create a new question bank entry."""
    return question_bank_service.create_question(db, data)


@router.get("/questions", response_model=List[QuestionBankQuestionResponse])
def list_questions(
    skill: Optional[str] = None,
    difficulty: Optional[int] = None,
    is_active: Optional[bool] = None,
    limit: int = 100,
    offset: int = 0,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """List questions with optional filters."""
    return question_bank_service.list_questions(db, skill, difficulty, is_active, limit, offset)


@router.get("/coverage", response_model=QuestionBankCoverageSummary)
def get_coverage_report(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get completeness report for the question bank."""
    return question_bank_service.get_coverage_report(db)


@router.post("/select", response_model=QuestionBankSelectionResult)
def select_questions_for_candidate(
    request: QuestionBankSelectionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Select 3 questions for a candidate's Skills phase."""
    return question_bank_service.select_questions_for_candidate(db, request)


@router.get("/questions/{question_id}", response_model=QuestionBankQuestionResponse)
def get_question(
    question_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get a single question by ID."""
    return question_bank_service.get_question(db, question_id)


@router.patch("/questions/{question_id}", response_model=QuestionBankQuestionResponse)
def update_question(
    question_id: UUID,
    data: QuestionBankQuestionUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update a question bank entry."""
    return question_bank_service.update_question(db, question_id, data)


@router.delete("/questions/{question_id}", response_model=QuestionBankQuestionResponse)
def deactivate_question(
    question_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Soft delete a question."""
    return question_bank_service.deactivate_question(db, question_id)


@router.post("/import", response_model=QuestionBankImportResponse)
def import_questions(
    request: QuestionBankImportRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Import questions from a JSON file."""
    return question_bank_service.bulk_import_from_json(db, request)


@router.post("/import/upload", response_model=QuestionBankImportResponse)
async def import_questions_upload(
    file: UploadFile = File(...),
    overwrite_existing: bool = Form(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Import questions from an uploaded JSON file."""
    import tempfile
    import os
    
    # Save uploaded file temporarily
    with tempfile.NamedTemporaryFile(mode='wb', delete=False, suffix='.json') as tmp:
        content = await file.read()
        tmp.write(content)
        tmp_path = tmp.name
    
    try:
        request = QuestionBankImportRequest(
            source_file=tmp_path,
            overwrite_existing=overwrite_existing
        )
        return question_bank_service.bulk_import_from_json(db, request)
    finally:
        os.unlink(tmp_path)
