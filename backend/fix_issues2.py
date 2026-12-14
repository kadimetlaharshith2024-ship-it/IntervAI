#!/usr/bin/env python
"""
Fix script for record_question_usage bug and normalize_skill casing.
"""
import sys
sys.path.insert(0, 'C:/Users/kadim/OneDrive/Desktop/IntervAI/backend')

from app.core.database import SessionLocal
from app.models.question_bank import QuestionBankQuestion, QuestionUsageHistory
from app.models.skill import Skill
from uuid import uuid4
from datetime import datetime, timezone

def fix_record_question_usage():
    """Fix the record_question_usage method to correctly get skill from question."""
    # The bug is in question_bank_service.py line 836
    # It's trying to access question.skill but question is an InterviewSession
    # The fix is to ensure we're querying the right object
    pass  # We'll fix this in the service file directly

def fix_normalize_skill_casing():
    """Update normalize_skill to return lowercase normalized form."""
    # This needs to be done in the service file
    pass

if __name__ == "__main__":
    fix_record_question_usage()
    fix_normalize_skill_casing()