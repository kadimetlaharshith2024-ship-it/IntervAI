"""Post-interview weakness identification and priority tracking."""

import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID

from sqlalchemy import and_
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core.canonicalizer import resolve_skill_record
from app.core.config import settings
from app.models.interview import InterviewAnswer, InterviewQuestion, InterviewSession
from app.models.learning import UserWeakness
from app.models.skill import Skill

logger = logging.getLogger(__name__)


def _normalize_subtopic(raw_label: Optional[str], fallback_display: str) -> Tuple[str, str]:
    """Return lowercase subtopic_key (<=100) and concise display text (<=120)."""
    cleaned = " ".join((raw_label or "").strip().split())
    # Strip parenthetical examples and verbose evaluator prefixes for clean task labels
    cleaned = re.sub(r"\([^)]*\)", "", cleaned).strip()
    cleaned = re.sub(
        r"^(?:candidate\s+(?:missed|failed\s+to\s+explain|lacked)|missed|missing|lacks?|specific|lack\s+of\s+understanding\s+of)\s+",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip(" :-–—.")
    cleaned = " ".join(cleaned.split())
    if not cleaned:
        cleaned = " ".join((fallback_display or "Core Concepts").strip().split())
    display = cleaned[:120]
    slug = re.sub(r"[^a-z0-9]+", "_", cleaned.lower()).strip("_")
    key = (slug or "core_concepts")[:100]
    return key, display


def _select_latest_evaluated_answers(db: Session, session_id: UUID) -> List[InterviewAnswer]:
    """Return one latest evaluated InterviewAnswer per question_id in slot order."""
    rows = (
        db.query(InterviewAnswer)
        .join(InterviewQuestion, InterviewAnswer.question_id == InterviewQuestion.id)
        .filter(
            InterviewAnswer.session_id == session_id,
            InterviewAnswer.status == "EVALUATED",
            InterviewAnswer.overall_score.isnot(None),
        )
        .order_by(
            InterviewQuestion.slot_position.asc().nullslast(),
            InterviewAnswer.attempt_number.desc(),
            InterviewAnswer.created_at.desc(),
        )
        .all()
    )
    latest_by_q: Dict[UUID, InterviewAnswer] = {}
    for ans in rows:
        if ans.question_id not in latest_by_q:
            latest_by_q[ans.question_id] = ans
    return list(latest_by_q.values())


def _collect_gap_items(answer: InterviewAnswer, allow_prose_fallback: bool = False) -> List[str]:
    """Merge concise gap/missing-concept items first; use prose weaknesses only as fallback."""
    raw_items: List[str] = []
    for field in (answer.identified_gaps, answer.missing_concepts):
        if isinstance(field, list):
            for entry in field:
                if isinstance(entry, str) and entry.strip():
                    raw_items.append(entry.strip())

    if not raw_items and allow_prose_fallback and isinstance(answer.weaknesses, list):
        for entry in answer.weaknesses:
            if isinstance(entry, str) and entry.strip():
                raw_items.append(" ".join(entry.strip().split()[:8]))

    seen_lower: set[str] = set()
    unique: List[str] = []
    for item in raw_items:
        norm = item.lower()
        if norm not in seen_lower:
            seen_lower.add(norm)
            unique.append(item[:200])
    return unique[:8]


def _compute_priority_score(severity: float, tier: int, occurrence_count: int) -> float:
    """Rank core engineering (tier=1) and repeated gaps higher than tier-2 tooling."""
    tier_bonus = 20.0 if (tier or 1) == 1 else 0.0
    recurrence_bonus = min(20.0, max(0, occurrence_count - 1) * 5.0)
    return round(severity + tier_bonus + recurrence_bonus, 2)


class WeaknessService:
    """Extracts and updates canonical user weaknesses from COMPLETED interviews."""

    def __init__(self, db: Session):
        self.db = db

    def extract_and_upsert_from_session(self, session_id: UUID) -> Dict[str, Any]:
        """Extract weak topics and update resolved skills once per COMPLETED session."""
        session = (
            self.db.query(InterviewSession)
            .filter(InterviewSession.id == session_id)
            .first()
        )
        if session is None:
            return {"success": False, "error": "Session not found"}

        if not session.user_id:
            return {"success": False, "skipped": True, "reason": "Session has no user_id"}

        if session.status != "COMPLETED":
            return {
                "success": False,
                "skipped": True,
                "reason": f"Session status is '{session.status}', expected COMPLETED",
            }

        state = dict(session.session_state or {})
        if state.get("weaknesses_extracted"):
            return {
                "success": False,
                "skipped": True,
                "reason": "Weaknesses already extracted for this session",
            }

        answers = _select_latest_evaluated_answers(self.db, session_id)
        min_required = getattr(settings, "MIN_EVALUATED_ANSWERS_FOR_LEVEL_UPDATE", 4)
        if len(answers) < min_required:
            return {
                "success": False,
                "skipped": True,
                "reason": f"Only {len(answers)} evaluated answers (minimum {min_required})",
            }

        weakness_threshold = getattr(settings, "LEARNING_WEAKNESS_THRESHOLD", 65.0)
        improved_threshold = getattr(settings, "LEARNING_IMPROVED_SCORE", 75.0)

        grouped_obs: Dict[Tuple[int, str], Dict[str, Any]] = {}
        strong_skill_obs: Dict[int, Tuple[float, int]] = {}

        for ans in answers:
            question = ans.question
            if question is None or not question.target_entity:
                continue

            skill = resolve_skill_record(self.db, question.target_entity)
            if skill is None:
                logger.warning(
                    f"Skipping weakness mapping for unresolved entity '{question.target_entity}' "
                    f"in session {session_id}"
                )
                continue

            score = float(ans.overall_score)
            difficulty = int(question.difficulty or 2)

            details = question.validation_details if isinstance(question.validation_details, dict) else {}
            is_widened = bool(details.get("widened_fallback"))

            if score >= improved_threshold and not is_widened:
                prev_best = strong_skill_obs.get(skill.id)
                if prev_best is None or (difficulty, score) > (prev_best[1], prev_best[0]):
                    strong_skill_obs[skill.id] = (score, difficulty)

            gap_items = _collect_gap_items(ans, allow_prose_fallback=(score < weakness_threshold))
            # Extract when score is below weakness threshold OR explicit missing concepts exist below mastery
            if score >= weakness_threshold and not (score < 85.0 and gap_items):
                continue

            # Split each distinct knowledge gap into its own trackable weakness item (up to 3 per question)
            gap_labels: List[str] = gap_items[:3] if gap_items else [
                question.question_family or question.category or skill.display_name or skill.canonical_name
            ]
            for gap_label in gap_labels:
                subtopic_key, subtopic_display = _normalize_subtopic(
                    gap_label,
                    skill.display_name or skill.canonical_name,
                )
                bucket_key = (skill.id, subtopic_key)
                if bucket_key not in grouped_obs:
                    grouped_obs[bucket_key] = {
                        "skill": skill,
                        "subtopic_key": subtopic_key,
                        "subtopic_display": subtopic_display,
                        "scores": [],
                        "difficulties": [],
                        "gaps": [],
                    }
                bucket = grouped_obs[bucket_key]
                bucket["scores"].append(score)
                bucket["difficulties"].append(difficulty)
                bucket["gaps"].extend([gap_label] if gap_items else [])

        now_utc = datetime.now(timezone.utc)
        created_count = 0
        updated_count = 0
        improved_count = 0

        for (_, _), obs in grouped_obs.items():
            skill: Skill = obs["skill"]
            avg_score = round(sum(obs["scores"]) / len(obs["scores"]), 2)
            min_diff = min(obs["difficulties"])
            severity = round(max(0.0, min(100.0, 100.0 - avg_score)), 2)

            # Deduplicate combined gap notes while preserving order
            merged_gaps: List[str] = []
            seen_gap_keys: set[str] = set()
            for gap in obs["gaps"]:
                low = gap.lower()
                if low not in seen_gap_keys:
                    seen_gap_keys.add(low)
                    merged_gaps.append(gap)

            existing = (
                self.db.query(UserWeakness)
                .filter(
                    and_(
                        UserWeakness.user_id == session.user_id,
                        UserWeakness.skill_id == skill.id,
                        UserWeakness.subtopic_key == obs["subtopic_key"],
                    )
                )
                .first()
            )

            if existing is None:
                occ = 1
                priority = _compute_priority_score(severity, skill.tier, occ)
                row = UserWeakness(
                    user_id=session.user_id,
                    skill_id=skill.id,
                    subtopic_key=obs["subtopic_key"],
                    subtopic_display=obs["subtopic_display"],
                    source_session_id=session.id,
                    last_source_session_id=session.id,
                    baseline_difficulty=min_diff,
                    baseline_score=avg_score,
                    latest_score=avg_score,
                    severity_score=severity,
                    priority_score=priority,
                    identified_gaps=merged_gaps[:8],
                    occurrence_count=occ,
                    status="OPEN",
                )
                self.db.add(row)
                created_count += 1
                continue

            if existing.last_source_session_id == session.id:
                continue

            existing.occurrence_count = (existing.occurrence_count or 0) + 1
            existing.latest_score = avg_score
            existing.severity_score = severity
            existing.priority_score = _compute_priority_score(
                severity, skill.tier, existing.occurrence_count
            )
            existing.last_source_session_id = session.id
            if existing.status == "IMPROVED":
                # Re-open if a previously resolved weakness regressed below threshold
                existing.baseline_score = avg_score
                existing.baseline_difficulty = min_diff
                existing.status = "OPEN"

            prior_gaps = list(existing.identified_gaps or [])
            prior_keys = {g.lower() for g in prior_gaps if isinstance(g, str)}
            for gap in merged_gaps:
                if gap.lower() not in prior_keys:
                    prior_gaps.append(gap)
                    prior_keys.add(gap.lower())
            existing.identified_gaps = prior_gaps[:8]
            existing.updated_at = now_utc
            updated_count += 1

        # Promote existing open/in-progress weaknesses when newly assessed at >= baseline_difficulty
        for skill_id, (best_score, max_diff) in strong_skill_obs.items():
            open_rows = (
                self.db.query(UserWeakness)
                .filter(
                    and_(
                        UserWeakness.user_id == session.user_id,
                        UserWeakness.skill_id == skill_id,
                        UserWeakness.status.in_(["OPEN", "IN_PROGRESS", "READY_FOR_REASSESSMENT"]),
                    )
                )
                .all()
            )
            for row in open_rows:
                if row.last_source_session_id == session.id:
                    continue
                row.latest_score = round(best_score, 2)
                row.last_source_session_id = session.id
                if max_diff >= (row.baseline_difficulty or 1):
                    row.status = "IMPROVED"
                    row.priority_score = 0.0
                    improved_count += 1
                row.updated_at = now_utc

        state["weaknesses_extracted"] = True
        state["weaknesses_extracted_at"] = now_utc.isoformat()
        session.session_state = state
        flag_modified(session, "session_state")

        self.db.commit()
        logger.info(
            f"Extracted weaknesses for session {session_id}: "
            f"created={created_count}, updated={updated_count}, improved={improved_count}"
        )
        return {
            "success": True,
            "created": created_count,
            "updated": updated_count,
            "improved": improved_count,
        }


def get_weakness_service(db: Session) -> WeaknessService:
    """Factory returning a WeaknessService bound to a database session."""
    return WeaknessService(db)
