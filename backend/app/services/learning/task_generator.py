"""Taxonomy-aware, zero-LLM baseline micro-task generation with bounded CAS LLM upgrades."""

from concurrent.futures import ThreadPoolExecutor
import json
import logging
from threading import Lock
from typing import Any, Callable, Dict, List, Optional, Set, Tuple
from uuid import UUID

from sqlalchemy import func, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.learning import DailyLearningTask, UserWeakness
from app.models.question_bank import QuestionBankQuestion
from app.models.skill import Skill
from app.services.learning.task_validator import (
    check_semantic_duplicate_for_skill,
    compute_normalized_hash,
    validate_task_prompt_structure,
)
from app.services.rag.embedding_service import embedding_service

logger = logging.getLogger(__name__)

_learning_pool_lock = Lock()
_learning_upgrade_pool: Optional[ThreadPoolExecutor] = None


def _get_learning_upgrade_pool() -> ThreadPoolExecutor:
    """Return bounded worker pool dedicated to async learning task upgrades."""
    global _learning_upgrade_pool
    with _learning_pool_lock:
        if _learning_upgrade_pool is None:
            workers = max(1, getattr(settings, "LEARNING_UPGRADE_MAX_WORKERS", 2))
            _learning_upgrade_pool = ThreadPoolExecutor(
                max_workers=workers, thread_name_prefix="learning-task-upgrade"
            )
        return _learning_upgrade_pool


def shutdown_learning_pools(wait: bool = True) -> None:
    """Shut down learning background worker pool gracefully on app exit."""
    global _learning_upgrade_pool
    with _learning_pool_lock:
        if _learning_upgrade_pool is not None:
            _learning_upgrade_pool.shutdown(wait=wait)
            _learning_upgrade_pool = None


def recover_stuck_learning_tasks(db: Session) -> int:
    """Reset any learning tasks left in GENERATING state after an unclean shutdown."""
    stuck = (
        db.query(DailyLearningTask)
        .filter(DailyLearningTask.slot_status == "GENERATING")
        .all()
    )
    for task in stuck:
        task.slot_status = "READY"
    if stuck:
        db.commit()
    return len(stuck)


# Plain, short template bank parameterized strictly from stored skill, subtopic, and gap fields
_FAMILY_PROMPTS: Dict[str, List[str]] = {
    "core_mechanism": [
        "In plain steps, how does {skill} handle {focus} under normal conditions?",
        "What core problem does {focus} solve in {skill}, and when should you use it?",
        "How would you explain {focus} in {skill} to a teammate using a quick example?",
    ],
    "practical_usage": [
        "In a typical {skill} workflow, how do you apply {focus} safely without common mistakes?",
        "When adding {focus} in {skill}, what key settings or checks matter most first?",
        "Walk through a real use case where {focus} improves your {skill} code.",
    ],
    "edge_case_debug": [
        "When {focus} fails or behaves unexpectedly in {skill}, what do you check first?",
        "What edge case most often breaks {focus} in {skill}, and how do you guard it?",
        "If latency spikes around {focus} in {skill}, how would you isolate the root cause?",
    ],
    "data_schema_query": [
        "In {skill}, how would you structure tables or indexes to keep {focus} queries fast?",
        "What query or locking pitfall hurts {focus} in {skill}, and how do you avoid it?",
        "How do you verify whether {skill} uses an efficient plan for {focus}?",
    ],
    "architecture_tradeoff": [
        "In {skill}, what trade-off do you weigh when tuning {focus} for higher scale?",
        "Between simpler maintenance and faster speed in {skill}, how should {focus} balance both?",
        "When load grows on {skill}, what limit does {focus} hit first?",
    ],
    "project_gap_repair": [
        "In your {project} work, how would you strengthen {focus} using {skill}?",
        "If you revisited {project} today, what small change in {focus} would improve {skill} reliability?",
    ],
}


def get_eligible_families_for_skill(
    skill: Skill,
    target_project: Optional[str] = None,
) -> List[str]:
    """Return task families eligible for a skill's taxonomy category (no name lists)."""
    cat = (skill.category or "").strip().lower()
    families: List[str] = ["core_mechanism", "practical_usage", "edge_case_debug"]

    db_cats = [c.strip().lower() for c in settings.DATABASE_CATEGORIES]
    if cat in db_cats or "data" in cat:
        families.append("data_schema_query")

    core_cats = [c.strip().lower() for c in settings.CORE_PROJECT_STACK_CATEGORIES]
    if cat in core_cats or (skill.tier or 1) == 1:
        families.append("architecture_tradeoff")

    if target_project and target_project.strip():
        families.append("project_gap_repair")

    return families


def pick_next_task_family(
    eligible_families: List[str],
    step_index: int,
    last_family_for_skill: Optional[str],
    family_counts_for_skill: Dict[str, int],
) -> str:
    """Pick an eligible task family that avoids consecutive repeats and progresses naturally."""
    preferred_by_step = {
        1: ("core_mechanism", "practical_usage", "data_schema_query"),
        2: ("practical_usage", "edge_case_debug", "project_gap_repair"),
        3: ("edge_case_debug", "architecture_tradeoff", "data_schema_query"),
    }
    preferred_order = preferred_by_step.get(step_index, ("edge_case_debug", "architecture_tradeoff"))

    candidates = [f for f in eligible_families if f != last_family_for_skill]
    if not candidates:
        candidates = list(eligible_families)

    # Sort by lowest usage count for this skill, then step affinity, then canonical order
    candidates.sort(
        key=lambda fam: (
            family_counts_for_skill.get(fam, 0),
            0 if fam in preferred_order else 1,
            preferred_order.index(fam) if fam in preferred_order else 99,
            fam,
        )
    )
    return candidates[0]


def _pick_focus_phrase(weakness: UserWeakness, skill: Skill) -> str:
    """Choose a clean focus phrase from subtopic/gaps without leaking long sentences."""
    if weakness.subtopic_display:
        return weakness.subtopic_display
    gaps = weakness.identified_gaps or []
    if gaps and isinstance(gaps[0], str):
        words = gaps[0].strip().split()[:4]
        if words:
            return " ".join(words)
    return skill.display_name or skill.canonical_name


def _derive_key_points(weakness: UserWeakness, skill: Skill, bank_q: Optional[QuestionBankQuestion]) -> List[str]:
    if bank_q is not None and isinstance(bank_q.key_points, list) and bank_q.key_points:
        cleaned = [str(k).strip() for k in bank_q.key_points if str(k).strip()]
        if cleaned:
            return cleaned[:4]

    points: List[str] = []
    for gap in (weakness.identified_gaps or []):
        if isinstance(gap, str) and gap.strip():
            points.append(gap.strip()[:120])
    focus = _pick_focus_phrase(weakness, skill)
    skill_name = skill.display_name or skill.canonical_name
    if len(points) < 2:
        points.append(f"Core behavior of {focus} in {skill_name}")
    if len(points) < 2:
        points.append("One concrete edge case or trade-off")
    return points[:4]


def build_learning_task_payload(
    db: Session,
    weakness: UserWeakness,
    skill: Skill,
    step_index: int,
    task_family: str,
    target_difficulty: int,
    past_skill_tasks: List[DailyLearningTask],
    existing_hashes: Set[str],
    excluded_source_qids: Set[UUID],
    target_project: Optional[str] = None,
) -> Optional[Dict]:
    """Build one validated, non-repetitive baseline or bank-backed daily micro-task."""
    skill_name = skill.display_name or skill.canonical_name
    focus = _pick_focus_phrase(weakness, skill)
    max_words = getattr(settings, "LEARNING_MAX_PROMPT_WORDS", 35)

    # 1. Try unused bank question for core/practical/edge families within length limits
    if task_family in ("core_mechanism", "practical_usage", "edge_case_debug"):
        bank_candidates = (
            db.query(QuestionBankQuestion)
            .filter(
                QuestionBankQuestion.is_active == True,
                (
                    (QuestionBankQuestion.skill_id == skill.id)
                    | (func.lower(QuestionBankQuestion.skill) == skill.canonical_name.lower())
                ),
                QuestionBankQuestion.difficulty_level <= max(1, min(target_difficulty, getattr(settings, "MAX_QUESTION_LEVEL", 4))),
            )
            .order_by(
                func.abs(QuestionBankQuestion.difficulty_level - target_difficulty).asc(),
                QuestionBankQuestion.usage_count.asc(),
                QuestionBankQuestion.id.asc(),
            )
            .limit(12)
            .all()
        )
        for cand_q in bank_candidates:
            if cand_q.id in excluded_source_qids:
                continue
            ok, _ = validate_task_prompt_structure(cand_q.question, existing_hashes=existing_hashes, max_words=max_words)
            if not ok:
                continue
            is_dup, vec, _ = check_semantic_duplicate_for_skill(cand_q.question, past_skill_tasks)
            if is_dup:
                continue
            key_points = _derive_key_points(weakness, skill, cand_q)
            return {
                "title": f"{skill_name}: {focus} (Step {step_index})",
                "concept_brief": (
                    f"Focus area from your recent interview: {focus} in {skill_name}. "
                    f"Review the core behavior and key trade-offs cleanly in 2-3 minutes, "
                    f"then explain your answer concisely below."
                ),
                "prompt_text": " ".join(cand_q.question.strip().split()),
                "expected_key_points": key_points,
                "normalized_hash": compute_normalized_hash(cand_q.question),
                "embedding": vec,
                "embedding_model": embedding_service.model_name if vec is not None else None,
                "source": "bank",
                "source_question_id": cand_q.id,
            }

    # 2. Deterministic plain-English baseline templates (iterate variations cleanly)
    templates = list(_FAMILY_PROMPTS.get(task_family, _FAMILY_PROMPTS["core_mechanism"]))
    # Append cross-family fallback variations so exhausted primary templates never stall generation
    for fallback_family in ("core_mechanism", "practical_usage", "edge_case_debug", "architecture_tradeoff"):
        if fallback_family != task_family:
            templates.extend(_FAMILY_PROMPTS.get(fallback_family, []))

    step_offset = max(0, step_index - 1)
    ordered_templates = templates[step_offset:] + templates[:step_offset]

    chosen_prompt: Optional[str] = None
    chosen_vec: Optional[List[float]] = None

    for raw_tpl in ordered_templates:
        rendered = raw_tpl.format(
            skill=skill_name,
            focus=focus,
            project=(target_project or "project"),
        )
        ok, _ = validate_task_prompt_structure(rendered, existing_hashes=existing_hashes, max_words=max_words)
        if not ok:
            continue
        is_dup, vec, _ = check_semantic_duplicate_for_skill(rendered, past_skill_tasks)
        if not is_dup:
            chosen_prompt = rendered
            chosen_vec = vec
            break

    if chosen_prompt is None:
        # Final numbered step formulation preserving uniqueness across revisions
        fallback_prompt = f"In step {step_index} for {skill_name}, how does {focus} prevent common errors?"
        ok, _ = validate_task_prompt_structure(fallback_prompt, existing_hashes=existing_hashes, max_words=max_words)
        if ok:
            chosen_prompt = fallback_prompt
            try:
                chosen_vec = embedding_service.embed_query(fallback_prompt)
            except Exception:
                chosen_vec = None

    if chosen_prompt is None:
        return None

    gaps_summary = "; ".join((weakness.identified_gaps or [])[:2])
    brief_detail = (
        f"Identified gap: {gaps_summary}. " if gaps_summary
        else f"Strengthen your fundamentals in {focus} for {skill_name}. "
    )
    concept_brief = (
        f"{brief_detail}"
        f"Take 3 minutes to review how {focus} works in {skill_name}, then write a crisp 2-3 sentence answer."
    )
    key_points = _derive_key_points(weakness, skill, None)

    return {
        "title": f"{skill_name}: {focus} (Step {step_index})",
        "concept_brief": concept_brief,
        "prompt_text": chosen_prompt,
        "expected_key_points": key_points,
        "normalized_hash": compute_normalized_hash(chosen_prompt),
        "embedding": chosen_vec,
        "embedding_model": embedding_service.model_name if chosen_vec is not None else None,
        "source": "baseline",
        "source_question_id": None,
    }


def upgrade_future_task_with_llm(
    task_id: UUID,
    expected_version: int,
    db_factory: Optional[Callable[[], Session]] = None,
    provider_override: Optional[Any] = None,
) -> Dict[str, Any]:
    """Personalize a queued PENDING baseline task with plain-English LLM text via atomic CAS."""
    from app.core.database import SessionLocal
    from app.services.llm.factory import get_llm_provider

    session_factory = db_factory or SessionLocal
    db = session_factory()
    try:
        task = db.query(DailyLearningTask).filter(DailyLearningTask.id == task_id).first()
        if task is None:
            return {"upgraded": False, "reason": "task_not_found"}
        if task.status != "PENDING" or task.version != expected_version:
            return {"upgraded": False, "reason": "task_already_changed_or_active"}

        skill = db.query(Skill).filter(Skill.id == task.skill_id).first()
        if skill is None:
            return {"upgraded": False, "reason": "skill_not_found"}

        past_tasks = (
            db.query(DailyLearningTask)
            .filter(
                DailyLearningTask.user_id == task.user_id,
                DailyLearningTask.skill_id == task.skill_id,
                DailyLearningTask.id != task.id,
            )
            .order_by(DailyLearningTask.created_at.desc())
            .limit(getattr(settings, "LEARNING_SIMILARITY_HISTORY_LIMIT", 10))
            .all()
        )
        existing_hashes = {t.normalized_hash for t in past_tasks}
        provider = provider_override or get_llm_provider()

        max_words = getattr(settings, "LEARNING_MAX_PROMPT_WORDS", 35)
        max_retries = getattr(settings, "LEARNING_UPGRADE_MAX_RETRIES", 2)
        skill_name = skill.display_name or skill.canonical_name
        avoid_list = "\n".join(f"- {t.prompt_text}" for t in past_tasks[:6]) or "None"

        last_rejection = ""
        for _ in range(max_retries + 1):
            retry_note = f"\nPrevious rejection to fix: {last_rejection}" if last_rejection else ""
            prompt = (
                f"Skill: {skill_name}\n"
                f"Subtopic: {task.subtopic_key}\n"
                f"Task Family: {task.task_family}\n"
                f"Difficulty: Level {task.difficulty}\n"
                f"Recent prompts to avoid repeating:\n{avoid_list}\n"
                f"Return JSON with keys: concept_brief (2 short sentences), prompt_text "
                f"(1 direct question, max {max_words} words, plain simple English, ends with '?'), "
                f"expected_key_points (list of 2-4 concise phrases).{retry_note}"
            )
            result = provider.generate_structured(
                prompt=prompt,
                system_instruction="You create concise 3-5 minute study micro-tasks for students.",
                temperature=0.3,
                timeout=max(10.0, getattr(settings, "LLM_REQUEST_TIMEOUT", 20.0)),
            )
            parsed = result.parsed_json if isinstance(result.parsed_json, dict) else {}
            if not parsed and result.raw_content:
                try:
                    parsed = json.loads(result.raw_content)
                except Exception:
                    parsed = {}

            cand_prompt = str(parsed.get("prompt_text") or "").strip()
            cand_brief = str(parsed.get("concept_brief") or "").strip()
            cand_kps = [
                str(kp).strip() for kp in (parsed.get("expected_key_points") or []) if str(kp).strip()
            ]
            ok, reason = validate_task_prompt_structure(
                cand_prompt, existing_hashes=existing_hashes, max_words=max_words
            )
            if not ok:
                last_rejection = reason
                continue

            is_dup, cand_vec, sim = check_semantic_duplicate_for_skill(cand_prompt, past_tasks)
            if is_dup:
                last_rejection = f"Too similar to prior task (sim={sim})"
                continue

            res = db.execute(
                update(DailyLearningTask)
                .where(
                    DailyLearningTask.id == task_id,
                    DailyLearningTask.version == expected_version,
                    DailyLearningTask.status == "PENDING",
                )
                .values(
                    concept_brief=cand_brief or task.concept_brief,
                    prompt_text=cand_prompt,
                    expected_key_points=cand_kps[:4] if cand_kps else task.expected_key_points,
                    normalized_hash=compute_normalized_hash(cand_prompt),
                    embedding=cand_vec,
                    embedding_model=embedding_service.model_name if cand_vec is not None else None,
                    source="llm",
                    slot_status="READY",
                    version=expected_version + 1,
                )
            )
            db.commit()
            if res.rowcount == 0:
                return {"upgraded": False, "reason": "cas_version_conflict"}
            return {"upgraded": True, "version": expected_version + 1, "prompt_text": cand_prompt}

        return {"upgraded": False, "reason": f"validation_failed:{last_rejection}"}
    except Exception as err:
        db.rollback()
        logger.warning(f"Background learning task upgrade failed for {task_id}: {err}")
        return {"upgraded": False, "reason": str(err)}
    finally:
        db.close()
