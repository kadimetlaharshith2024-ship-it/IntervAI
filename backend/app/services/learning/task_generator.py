"""Taxonomy-aware, zero-LLM baseline micro-task generation with bank fallback."""

import logging
from typing import Dict, List, Optional, Set, Tuple
from uuid import UUID

from sqlalchemy import func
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
