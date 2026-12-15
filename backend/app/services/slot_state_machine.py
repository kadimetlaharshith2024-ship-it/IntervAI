"""
Slot State Machine for InterviewQuestion.

Provides atomic, race-safe state transitions for the slot_status field:
PENDING -> GENERATING -> READY | FAILED

Uses database-level compare-and-swap (UPDATE ... WHERE status = expected)
to ensure atomic transitions without race conditions.
"""
from enum import Enum
from typing import Optional
from sqlalchemy.orm import Session
from sqlalchemy import and_
from app.models.interview import InterviewQuestion


class SlotStatus(str, Enum):
    """Valid slot statuses."""
    PENDING = "PENDING"
    GENERATING = "GENERATING"
    READY = "READY"
    FAILED = "FAILED"


# Valid transitions: from_status -> set of allowed to_status
VALID_TRANSITIONS = {
    SlotStatus.PENDING: {SlotStatus.GENERATING, SlotStatus.FAILED, SlotStatus.READY},
    SlotStatus.GENERATING: {SlotStatus.READY, SlotStatus.FAILED},
    SlotStatus.READY: {SlotStatus.GENERATING},  # Allow regeneration
    SlotStatus.FAILED: {SlotStatus.GENERATING},  # Allow retry
}


class SlotStateMachineError(Exception):
    """Raised when a slot state transition is invalid."""
    pass


class SlotStateMachine:
    """Manages atomic state transitions for InterviewQuestion slots."""
    
    @staticmethod
    def can_transition(from_status: str, to_status: str) -> bool:
        """Check if a transition is valid."""
        try:
            from_enum = SlotStatus(from_status)
            to_enum = SlotStatus(to_status)
            return to_enum in VALID_TRANSITIONS.get(from_enum, set())
        except ValueError:
            return False
    
    @classmethod
    def transition(
        cls,
        db: Session,
        question_id: str,
        from_status: str,
        to_status: str,
        error_message: Optional[str] = None,
        lock_row: bool = True
    ) -> bool:
        """
        Atomically transition a question's slot_status.
        
        Uses compare-and-swap: UPDATE ... WHERE id = ? AND slot_status = from_status
        
        Args:
            db: Database session
            question_id: UUID of the InterviewQuestion
            from_status: Expected current status
            to_status: New status to set
            error_message: Optional error message (for FAILED transitions)
            lock_row: If True, use SELECT FOR UPDATE to lock the row
            
        Returns:
            True if transition succeeded, False if current status didn't match
            
        Raises:
            SlotStateMachineError: If transition is not valid
        """
        # Validate transition
        if not cls.can_transition(from_status, to_status):
            raise SlotStateMachineError(
                f"Invalid slot status transition: {from_status} -> {to_status}"
            )
        
        # Build query with compare-and-swap
        query = db.query(InterviewQuestion).filter(
            InterviewQuestion.id == question_id,
            InterviewQuestion.slot_status == from_status
        )
        
        if lock_row:
            # Lock the row to prevent concurrent modifications
            query = query.with_for_update()
        
        question = query.first()
        
        if not question:
            # Either question doesn't exist, or status didn't match
            return False
        
        # Perform transition
        question.slot_status = to_status
        if error_message is not None:
            question.generation_error = error_message
        
        db.commit()
        return True
    
    @classmethod
    def start_generation(cls, db: Session, question_id: str) -> bool:
        """Transition from PENDING to GENERATING."""
        return cls.transition(db, question_id, SlotStatus.PENDING, SlotStatus.GENERATING)
    
    @classmethod
    def mark_ready(cls, db: Session, question_id: str) -> bool:
        """Transition from GENERATING to READY."""
        return cls.transition(db, question_id, SlotStatus.GENERATING, SlotStatus.READY)
    
    @classmethod
    def mark_failed(cls, db: Session, question_id: str, error_message: str) -> bool:
        """Transition from GENERATING (or PENDING) to FAILED."""
        # Try GENERATING -> FAILED first, then PENDING -> FAILED
        if cls.transition(db, question_id, SlotStatus.GENERATING, SlotStatus.FAILED, error_message):
            return True
        return cls.transition(db, question_id, SlotStatus.PENDING, SlotStatus.FAILED, error_message)
    
    @classmethod
    def retry_generation(cls, db: Session, question_id: str) -> bool:
        """Transition from FAILED or READY back to GENERATING for retry."""
        # Try FAILED -> GENERATING first, then READY -> GENERATING
        if cls.transition(db, question_id, SlotStatus.FAILED, SlotStatus.GENERATING):
            return True
        return cls.transition(db, question_id, SlotStatus.READY, SlotStatus.GENERATING)
    
    @classmethod
    def get_status(cls, db: Session, question_id: str) -> Optional[str]:
        """Get current slot status."""
        question = db.query(InterviewQuestion).filter(
            InterviewQuestion.id == question_id
        ).first()
        return question.slot_status if question else None
    
    @classmethod
    def get_stuck_generating(cls, db: Session, session_id: str) -> list:
        """Get all questions stuck in GENERATING state for a session (for recovery)."""
        return db.query(InterviewQuestion).filter(
            InterviewQuestion.session_id == session_id,
            InterviewQuestion.slot_status == SlotStatus.GENERATING
        ).all()
    
    @classmethod
    def get_pending_questions(cls, db: Session, session_id: str) -> list:
        """Get all questions in PENDING state for a session."""
        return db.query(InterviewQuestion).filter(
            InterviewQuestion.session_id == session_id,
            InterviewQuestion.slot_status == SlotStatus.PENDING
        ).all()


# Convenience functions for common operations
def transition_slot_status(
    db: Session,
    question_id: str,
    from_status: str,
    to_status: str,
    error_message: Optional[str] = None
) -> bool:
    """Convenience function for slot status transitions."""
    return SlotStateMachine.transition(db, question_id, from_status, to_status, error_message)


def start_question_generation(db: Session, question_id: str) -> bool:
    """Mark a question as being generated."""
    return SlotStateMachine.start_generation(db, question_id)


def complete_question_generation(db: Session, question_id: str) -> bool:
    """Mark a question as ready."""
    return SlotStateMachine.mark_ready(db, question_id)


def fail_question_generation(db: Session, question_id: str, error_message: str) -> bool:
    """Mark a question generation as failed."""
    return SlotStateMachine.mark_failed(db, question_id, error_message)


def retry_question_generation(db: Session, question_id: str) -> bool:
    """Retry a failed or ready question."""
    return SlotStateMachine.retry_generation(db, question_id)


def get_slot_status(db: Session, question_id: str) -> Optional[str]:
    """Get current slot status."""
    return SlotStateMachine.get_status(db, question_id)


def recover_stuck_generating(db: Session, session_id: str) -> int:
    """
    Recover questions stuck in GENERATING state.
    
    Returns number of questions recovered.
    """
    stuck = SlotStateMachine.get_stuck_generating(db, session_id)
    count = 0
    for q in stuck:
        # Reset to PENDING for retry
        if SlotStateMachine.transition(db, q.id, SlotStatus.GENERATING, SlotStatus.PENDING):
            count += 1
    return count