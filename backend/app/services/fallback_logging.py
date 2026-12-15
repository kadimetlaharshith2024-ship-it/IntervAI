"""
Fallback Logging Service

Logs when a skill has fewer than 3 usable bank questions at session creation,
and records which skills triggered fallback. Outputs to a log file that the
coverage report can read.
"""
import logging
import json
import os
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set
from uuid import UUID
from pathlib import Path
from threading import Lock

from sqlalchemy.orm import Session

from app.models.skill import Skill
from app.models.question_bank import QuestionBankQuestion

logger = logging.getLogger(__name__)

# Log file for fallback events
FALLBACK_LOG_DIR = Path(__file__).parent.parent / "logs"
FALLBACK_LOG_DIR.mkdir(exist_ok=True)
FALLBACK_LOG_FILE = FALLBACK_LOG_DIR / "fallback_log.jsonl"

# In-memory cache for quick access
_fallback_cache: Dict[str, Dict] = {}
_cache_lock = Lock()

# Threshold for fallback (fewer than 3 questions)
FALLBACK_THRESHOLD = 3


def log_fallback_skill(
    skill_name: str,
    difficulty: int,
    available_count: int,
    session_id: Optional[str] = None,
    question_type: str = "skill_based",
    fallback_action: str = "used_backup_question"
) -> None:
    """
    Log a skill that triggered fallback due to insufficient questions.
    
    Args:
        skill_name: Canonical skill name
        difficulty: Difficulty level (1-5)
        available_count: Number of usable questions available
        session_id: Optional session ID that triggered the fallback
        question_type: Type of question (skill_based, project_based)
        fallback_action: What fallback action was taken
    """
    timestamp = datetime.now(timezone.utc).isoformat()
    
    entry = {
        "timestamp": timestamp,
        "skill_name": skill_name,
        "difficulty": difficulty,
        "available_count": available_count,
        "threshold": FALLBACK_THRESHOLD,
        "session_id": session_id,
        "question_type": question_type,
        "fallback_action": fallback_action,
    }
    
    # Write to log file (JSONL format for easy parsing)
    try:
        with open(FALLBACK_LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except Exception as e:
        logger.warning(f"Failed to write fallback log: {e}")
    
    # Update in-memory cache
    with _cache_lock:
        key = f"{skill_name}_L{difficulty}"
        if key not in _fallback_cache:
            _fallback_cache[key] = {
                "skill_name": skill_name,
                "difficulty": difficulty,
                "fallback_count": 0,
                "first_fallback": timestamp,
                "last_fallback": timestamp,
                "min_available": available_count,
                "sessions_triggered": set(),
            }
        cache_entry = _fallback_cache[key]
        cache_entry["fallback_count"] += 1
        cache_entry["last_fallback"] = timestamp
        cache_entry["min_available"] = min(cache_entry["min_available"], available_count)
        if session_id:
            cache_entry["sessions_triggered"].add(session_id)
    
    logger.warning(
        f"FALLBACK TRIGGERED: skill={skill_name} difficulty={difficulty} "
        f"available={available_count} threshold={FALLBACK_THRESHOLD} "
        f"session={session_id} action={fallback_action}"
    )


def check_skill_coverage(
    skill_name: str,
    difficulty: int,
    db: Session,
    min_questions: int = FALLBACK_THRESHOLD
) -> Dict[str, any]:
    """
    Check if a skill has enough usable questions at a difficulty level.
    
    Returns:
        Dict with coverage info: has_enough, available_count, min_questions, skill_name, difficulty
    """
    count = db.query(QuestionBankQuestion).filter(
        QuestionBankQuestion.skill == skill_name,
        QuestionBankQuestion.difficulty_level == difficulty,
        QuestionBankQuestion.is_active == True
    ).count()
    
    return {
        "skill_name": skill_name,
        "difficulty": difficulty,
        "available_count": count,
        "min_questions": min_questions,
        "has_enough": count >= min_questions,
    }


def check_session_skill_coverage(
    session_id: str,
    db: Session,
    min_questions: int = FALLBACK_THRESHOLD
) -> List[Dict[str, any]]:
    """
    Check all skills for a session and log any that trigger fallback.
    
    Returns list of skills that have insufficient questions.
    """
    from app.models.interview import InterviewSession
    from app.models.skill import ResumeSkill
    
    # Convert string session_id to UUID for database query
    session_uuid = UUID(session_id) if isinstance(session_id, str) else session_id
    
    session = db.query(InterviewSession).filter(InterviewSession.id == session_uuid).first()
    if not session:
        return []
    
    # Get resume skills
    resume_skills = db.query(ResumeSkill).filter(
        ResumeSkill.resume_id == session.resume_id
    ).all()
    
    fallback_skills = []
    
    for rs in resume_skills:
        skill = db.query(Skill).filter(Skill.id == rs.skill_id).first()
        if not skill:
            continue
        
        # Check all difficulty levels
        for difficulty in range(1, 6):
            coverage = check_skill_coverage(skill.canonical_name, difficulty, db, min_questions)
            if not coverage["has_enough"]:
                log_fallback_skill(
                    skill_name=skill.canonical_name,
                    difficulty=difficulty,
                    available_count=coverage["available_count"],
                    session_id=session_id,
                    question_type="skill_based",
                    fallback_action="will_use_backup_or_easier_difficulty"
                )
                fallback_skills.append(coverage)
    
    return fallback_skills


def get_fallback_summary() -> Dict[str, any]:
    """Get summary of all fallback events from cache."""
    with _cache_lock:
        total_fallbacks = sum(e["fallback_count"] for e in _fallback_cache.values())
        unique_skills = len(_fallback_cache)
        unique_sessions = set()
        for e in _fallback_cache.values():
            unique_sessions.update(e["sessions_triggered"])
        
        # Sort by fallback count descending
        sorted_entries = sorted(
            _fallback_cache.values(),
            key=lambda x: x["fallback_count"],
            reverse=True
        )
        
        return {
            "total_fallback_events": total_fallbacks,
            "unique_skill_difficulty_pairs": unique_skills,
            "unique_sessions_affected": len(unique_sessions),
            "top_fallback_skills": [
                {
                    "skill": e["skill_name"],
                    "difficulty": e["difficulty"],
                    "fallback_count": e["fallback_count"],
                    "min_available": e["min_available"],
                    "sessions_affected": len(e["sessions_triggered"]),
                }
                for e in sorted_entries[:20]
            ],
        }


def get_fallback_skills_list() -> List[Dict[str, any]]:
    """Get list of all skills that triggered fallback, for coverage report."""
    with _cache_lock:
        return [
            {
                "skill": e["skill_name"],
                "difficulty": e["difficulty"],
                "fallback_count": e["fallback_count"],
                "min_available": e["min_available"],
                "first_fallback": e["first_fallback"],
                "last_fallback": e["last_fallback"],
                "sessions_affected": len(e["sessions_triggered"]),
            }
            for e in _fallback_cache.values()
        ]


def clear_fallback_cache():
    """Clear the in-memory fallback cache (for testing)."""
    with _cache_lock:
        _fallback_cache.clear()


def load_fallback_log_file() -> List[Dict]:
    """Load fallback events from log file."""
    if not FALLBACK_LOG_FILE.exists():
        return []
    
    events = []
    try:
        with open(FALLBACK_LOG_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        events.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
    except Exception as e:
        logger.warning(f"Failed to load fallback log file: {e}")
    
    return events
