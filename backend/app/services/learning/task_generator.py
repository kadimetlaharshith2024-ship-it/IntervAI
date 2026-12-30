"""Taxonomy-aware, zero-LLM baseline micro-task generation with bounded CAS LLM upgrades."""

from concurrent.futures import ThreadPoolExecutor
import json
import logging
import random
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
    get_task_prompt_text,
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


# Clean generic fallback teaching templates (zero hardcoded tech names)
_FAMILY_TEACHING: Dict[str, List[Tuple[str, str]]] = {
    "core_mechanism": [
        (
            "In {skill}, understanding {focus} starts with its core responsibility and execution flow. Rather than treating {focus} as a black box, focus on what inputs it accepts, what state it maintains, and what guarantees it provides to callers.",
            "Under normal load, {focus} coordinates work predictably across your {skill} application. Most interview gaps around {focus} ({gap_hint}) come from skipping boundary checks or misunderstanding how state changes under failure."
        ),
        (
            "The main reason {focus} exists in {skill} is to keep behavior consistent and maintainable as complexity grows. Knowing how {focus} interacts with surrounding components prevents subtle runtime bugs.",
            "When explaining {focus} in an interview, walk step-by-step through the lifecycle, highlight one common pitfall, and state how you verify expected behavior in production."
        ),
    ],
    "practical_usage": [
        (
            "Applying {focus} cleanly in {skill} means establishing safe defaults, validating inputs early, and handling expected error paths explicitly. Small configuration mistakes often surface only when real traffic arrives.",
            "In day-to-day {skill} engineering, pair {focus} with clear observability and regression checks so issues around {gap_hint} are caught before deployment."
        ),
    ],
    "edge_case_debug": [
        (
            "When {focus} behaves unexpectedly in {skill}, isolate the root cause systematically: verify inputs and configuration first, inspect state transitions second, and check resource or timeout limits third.",
            "Edge cases around {focus} ({gap_hint}) usually appear under partial failures, retries, or unexpected data shapes. Guarding those boundaries early keeps failures localized and recoverable."
        ),
    ],
    "data_schema_query": [
        (
            "Designing data access around {focus} in {skill} starts with actual query and write patterns. Aligning indexes, constraints, and transaction boundaries keeps latency predictable as data volume grows.",
            "Before tuning queries for {focus}, inspect execution plans and watch for lock contention or full scans triggered by {gap_hint}."
        ),
    ],
    "architecture_tradeoff": [
        (
            "Scaling {focus} in {skill} always balances simplicity, latency, consistency, and operational overhead. Choosing a more complex design only pays off when actual bottlenecks justify the maintenance cost.",
            "In architecture discussions on {focus} ({gap_hint}), explain what breaks first as load increases, which metric signals that limit, and how you evolve the design incrementally."
        ),
    ],
    "project_gap_repair": [
        (
            "In your {project} work, strengthening {focus} in {skill} directly closes the reliability gap around {gap_hint}. Adding explicit guardrails at component boundaries prevents silent failures.",
            "Start with the highest-leverage boundary check for {focus}, add targeted test coverage, and verify how the system behaves when downstream dependencies degrade."
        ),
    ],
}


def _fill_teaching_template(
    weakness: UserWeakness,
    skill: Skill,
    task_family: str,
    step_index: int,
    target_project: Optional[str] = None,
) -> Tuple[str, str]:
    """Build clean, non-placeholder fallback teaching paragraphs from stored weakness fields."""
    skill_name = skill.display_name or skill.canonical_name
    focus = _pick_focus_phrase(weakness, skill)
    gaps = [str(g).strip() for g in (weakness.identified_gaps or []) if str(g).strip()]
    gap_hint = "; ".join(gaps[:2]) if gaps else f"{focus} fundamentals"
    project = (target_project or "project").strip() or "project"

    templates = _FAMILY_TEACHING.get(task_family, _FAMILY_TEACHING["core_mechanism"])
    para1_tpl, para2_tpl = templates[(step_index - 1) % len(templates)]
    para1 = para1_tpl.format(skill=skill_name, focus=focus, gap_hint=gap_hint, project=project)
    para2 = para2_tpl.format(skill=skill_name, focus=focus, gap_hint=gap_hint, project=project)
    return para1, para2


def _build_baseline_mcqs(weakness: UserWeakness, skill: Skill, task_family: str) -> List[Dict[str, Any]]:
    """Build 3 fallback progressive MCQs (easy, medium, hard) without hardcoded tech names."""
    skill_name = skill.display_name or skill.canonical_name
    focus = _pick_focus_phrase(weakness, skill)
    gaps = [str(g).strip() for g in (weakness.identified_gaps or []) if str(g).strip()]
    gap_note = gaps[0] if gaps else f"core {focus} behavior"

    return [
        {
            "question": f"What is the primary purpose of {focus} in {skill_name}?",
            "options": [
                f"To manage {focus} behavior predictably and prevent {gap_note}",
                "To bypass input validation and error handling completely",
                "To replace automated testing in production environments",
                "To store unrelated UI styling assets in memory",
            ],
            "correct_index": 0,
            "difficulty_tier": "easy",
            "explanation": f"{focus} in {skill_name} exists to handle {focus} predictably and address {gap_note}.",
        },
        {
            "question": f"When applying {focus} in a {skill_name} workflow, what practice prevents common failures?",
            "options": [
                "Ignoring boundary conditions until errors appear in production",
                f"Validating assumptions and handling edge cases tied to {gap_note}",
                "Disabling logging so errors remain silent",
                "Duplicating state across uncoordinated components",
            ],
            "correct_index": 1,
            "difficulty_tier": "medium",
            "explanation": f"Validating boundaries and handling {gap_note} prevents silent failures when using {focus}.",
        },
        {
            "question": f"Under higher load or partial failure in {skill_name}, what trade-off matters most for {focus}?",
            "options": [
                "Eliminating all observability to save CPU cycles",
                "Assuming single-node state never degrades or restarts",
                f"Balancing consistency, latency, and fault isolation around {focus}",
                "Hardcoding environment limits directly into client code",
            ],
            "correct_index": 2,
            "difficulty_tier": "hard",
            "explanation": f"At scale, {focus} requires balancing consistency, latency, and failure isolation.",
        },
    ]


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
    """Choose a concise focus phrase (<=6 words) so prompts read naturally."""
    raw = (weakness.subtopic_display or "").strip()
    if not raw:
        gaps = weakness.identified_gaps or []
        if gaps and isinstance(gaps[0], str):
            raw = gaps[0].strip()
    if raw:
        words = raw.split()
        return " ".join(words[:6])
    return skill.display_name or skill.canonical_name


def _matches_gap_focus(cand_q: QuestionBankQuestion, focus: str) -> bool:
    """Ensure bank questions match the specific knowledge gap rather than unrelated topics."""
    focus_tokens = {
        tok for tok in focus.lower().split()
        if len(tok) >= 4 and tok not in {"with", "from", "that", "this", "role", "flow", "details"}
    }
    if not focus_tokens:
        return False
    haystack = f"{cand_q.topic or ''} {cand_q.question or ''}".lower()
    return any(tok in haystack for tok in focus_tokens)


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
    """Build one validated, non-repetitive baseline or bank-backed daily micro-task with MCQs."""
    skill_name = skill.display_name or skill.canonical_name
    focus = _pick_focus_phrase(weakness, skill)
    max_words = getattr(settings, "LEARNING_MAX_PROMPT_WORDS", 35)

    # Generate fallback teaching content (2 paragraphs) and 3 progressive MCQs
    teaching_para1, teaching_para2 = _fill_teaching_template(
        weakness, skill, task_family, step_index, target_project=target_project
    )
    mcq_questions = _build_baseline_mcqs(weakness, skill, task_family)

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
            if not _matches_gap_focus(cand_q, focus):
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
                "teaching_paragraph_1": teaching_para1,
                "teaching_paragraph_2": teaching_para2,
                "mcq_questions": mcq_questions,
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
    # Use teaching content as concept_brief equivalent for backwards compat
    concept_brief = f"{teaching_para1} {teaching_para2}"
    key_points = _derive_key_points(weakness, skill, None)

    return {
        "title": f"{skill_name}: {focus} (Step {step_index})",
        "teaching_paragraph_1": teaching_para1,
        "teaching_paragraph_2": teaching_para2,
        "mcq_questions": mcq_questions,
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
        avoid_list = "\n".join(f"- {get_task_prompt_text(t)}" for t in past_tasks[:6]) or "None"

        last_rejection = ""
        for _ in range(max_retries + 1):
            retry_note = f"\nPrevious rejection to fix: {last_rejection}" if last_rejection else ""
            prompt = (
                f"Skill: {skill_name}\n"
                f"Subtopic: {task.subtopic_key}\n"
                f"Task Family: {task.task_family}\n"
                f"Difficulty: Level {task.difficulty}\n"
                f"Recent prompts to avoid repeating:\n{avoid_list}\n"
                f"Return JSON with keys: teaching_paragraph_1 (2-3 sentences), teaching_paragraph_2 (2-3 sentences), "
                f"mcq_questions (list of 3 objects with question, options[4], correct_index, explanation), "
                f"expected_key_points (list of 2-4 concise phrases).{retry_note}"
            )
            result = provider.generate_structured(
                prompt=prompt,
                system_instruction="You create concise 3-5 minute study micro-tasks with teaching content and MCQs.",
                temperature=0.3,
                timeout=max(10.0, getattr(settings, "LLM_REQUEST_TIMEOUT", 20.0)),
            )
            parsed = result.parsed_json if isinstance(result.parsed_json, dict) else {}
            if not parsed and result.raw_content:
                try:
                    parsed = json.loads(result.raw_content)
                except Exception:
                    parsed = {}

            cand_para1 = str(parsed.get("teaching_paragraph_1") or "").strip()
            cand_para2 = str(parsed.get("teaching_paragraph_2") or "").strip()
            cand_mcqs = parsed.get("mcq_questions") or []
            cand_kps = [
                str(kp).strip() for kp in (parsed.get("expected_key_points") or []) if str(kp).strip()
            ]

            # Validate MCQs
            if not cand_para1 or not cand_para2 or not isinstance(cand_mcqs, list) or len(cand_mcqs) < 3:
                last_rejection = "Missing required fields: teaching_paragraph_1, teaching_paragraph_2, or 3 mcq_questions"
                continue

            valid_mcqs = True
            for mcq in cand_mcqs[:3]:
                if not all(k in mcq for k in ("question", "options", "correct_index", "explanation")):
                    valid_mcqs = False
                    break
                if not isinstance(mcq["options"], list) or len(mcq["options"]) != 4:
                    valid_mcqs = False
                    break
                if not isinstance(mcq["correct_index"], int) or not (0 <= mcq["correct_index"] <= 3):
                    valid_mcqs = False
                    break
            if not valid_mcqs:
                last_rejection = "Invalid MCQ format: each needs question, options[4], correct_index(0-3), explanation"
                continue

            # Check prompt (use first MCQ question as prompt_text for validator)
            cand_prompt = cand_mcqs[0].get("question", "")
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
                    teaching_paragraph_1=cand_para1,
                    teaching_paragraph_2=cand_para2,
                    mcq_questions=cand_mcqs[:3],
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


_DIFFICULTY_TIERS: Tuple[str, str, str] = ("easy", "medium", "hard")


def _parse_llm_json(result: Any) -> Dict[str, Any]:
    parsed = result.parsed_json if isinstance(getattr(result, "parsed_json", None), dict) else {}
    if not parsed and getattr(result, "raw_content", None):
        try:
            loaded = json.loads(result.raw_content)
            if isinstance(loaded, dict):
                parsed = loaded
        except Exception:
            parsed = {}
    return parsed


def _is_valid_three_tier_mcqs(mcqs: Any) -> bool:
    if not isinstance(mcqs, list) or len(mcqs) != 3:
        return False
    tiers = [str(m.get("difficulty_tier") or "").lower() for m in mcqs if isinstance(m, dict)]
    if tiers != list(_DIFFICULTY_TIERS):
        return False
    for m in mcqs:
        opts = m.get("options")
        c_idx = m.get("correct_index")
        if not str(m.get("question") or "").strip():
            return False
        if not isinstance(opts, list) or len(opts) != 4 or len({str(o).strip().lower() for o in opts if str(o).strip()}) != 4:
            return False
        if not isinstance(c_idx, int) or not (0 <= c_idx <= 3):
            return False
    return True


def _validate_and_normalize_mcqs(raw_mcqs: Any, task_id: UUID) -> Optional[List[Dict[str, Any]]]:
    """Validate 3 progressive MCQs (4 unique options, 1 correct) and vary option order."""
    if not isinstance(raw_mcqs, list) or len(raw_mcqs) < 3:
        return None

    normalized: List[Dict[str, Any]] = []
    rng = random.Random(str(task_id))

    for idx, item in enumerate(raw_mcqs[:3]):
        if not isinstance(item, dict):
            return None
        question = " ".join(str(item.get("question") or "").split())
        explanation = " ".join(str(item.get("explanation") or "").split())
        raw_options = item.get("options")
        correct_idx = item.get("correct_index")

        if not question or not explanation:
            return None
        if not isinstance(raw_options, list) or len(raw_options) != 4:
            return None
        options = [" ".join(str(opt).split()) for opt in raw_options]
        if any(not opt for opt in options) or len({opt.lower() for opt in options}) != 4:
            return None
        if not isinstance(correct_idx, int) or not (0 <= correct_idx <= 3):
            return None

        # Deterministically permute options so the correct option isn't stuck at index 0
        correct_text = options[correct_idx]
        indices = [0, 1, 2, 3]
        rng.shuffle(indices)
        shuffled_options = [options[i] for i in indices]
        new_correct_idx = shuffled_options.index(correct_text)

        normalized.append(
            {
                "question": question,
                "options": shuffled_options,
                "correct_index": new_correct_idx,
                "difficulty_tier": _DIFFICULTY_TIERS[idx],
                "explanation": explanation,
            }
        )

    return normalized


def _task_context_fields(db: Session, task: DailyLearningTask) -> Tuple[str, str, str, str]:
    skill = db.query(Skill).filter(Skill.id == task.skill_id).first()
    skill_name = (skill.display_name or skill.canonical_name) if skill else "Engineering"
    category = (skill.category or "General") if skill else "General"
    weakness = (
        db.query(UserWeakness).filter(UserWeakness.id == task.weakness_id).first()
        if task.weakness_id
        else None
    )
    subtopic = (
        weakness.subtopic_display
        if weakness and weakness.subtopic_display
        else task.subtopic_key.replace("_", " ")
    )
    gaps_list = [str(g).strip() for g in (weakness.identified_gaps or []) if str(g).strip()] if weakness else []
    gaps_text = "; ".join(gaps_list[:4]) if gaps_list else f"Strengthen understanding of {subtopic}"
    return skill_name, category, subtopic, gaps_text


def generate_lesson_paragraphs_with_gemini(
    db: Session,
    task: DailyLearningTask,
    provider_override: Optional[Any] = None,
) -> DailyLearningTask:
    """Generate clear, interview-ready 2-paragraph teaching content via Gemini API."""
    if (
        task.source in ("gemini_lesson", "gemini")
        and len((task.teaching_paragraph_1 or "").strip()) >= 80
        and len((task.teaching_paragraph_2 or "").strip()) >= 80
    ):
        if task.source == "gemini" and task.content_status != "READY":
            task.content_status = "READY"
            db.commit()
        elif task.source == "gemini_lesson" and task.content_status not in ("PARAGRAPHS_READY", "QUESTIONS_GENERATING", "READY"):
            task.content_status = "PARAGRAPHS_READY"
            db.commit()
        return task

    from app.services.llm.factory import get_llm_provider

    task.content_status = "PARAGRAPHS_GENERATING"
    db.commit()

    skill_name, category, subtopic, gaps_text = _task_context_fields(db, task)
    try:
        provider = provider_override or get_llm_provider(role="generation")
        prompt = (
            f"Skill: {skill_name} (Category: {category})\n"
            f"Weakness / Focus Topic: {subtopic}\n"
            f"Observed Interview Gaps: {gaps_text}\n"
            f"Lesson Focus: {task.task_family.replace('_', ' ')} (Difficulty Level {task.difficulty}/4)\n\n"
            "Write a crystal-clear, high-signal micro-lesson that prepares the learner for a 90-second study read "
            "before answering 3 progressive questions (Easy, Medium, Hard) on this exact gap.\n"
            "Return strict JSON with keys:\n"
            "- teaching_paragraph_1: 3-4 clear sentences explaining the core mechanism, mental model, and why it matters.\n"
            "- teaching_paragraph_2: 3-4 clear sentences covering practical usage, concrete failure modes/pitfalls, "
            "and key trade-offs or edge cases directly relevant to the observed interview gaps.\n"
            "- expected_key_points: array of 3-4 concise key phrases covered in the two paragraphs.\n"
            "Rules: No placeholders, no markdown headings inside paragraphs, accurate technical depth, plain crisp English."
        )
        result = provider.generate_structured(
            prompt=prompt,
            system_instruction=(
                "You are an expert technical mentor at IntervAI. Write concise, deeply accurate, "
                "interview-focused micro-lessons tailored to the candidate's real interview gap."
            ),
            temperature=0.3,
            timeout=max(12.0, getattr(settings, "LLM_REQUEST_TIMEOUT", 20.0)),
        )
        parsed = _parse_llm_json(result)
        p1 = " ".join(str(parsed.get("teaching_paragraph_1") or "").split())
        p2 = " ".join(str(parsed.get("teaching_paragraph_2") or "").split())
        kps = [str(k).strip() for k in (parsed.get("expected_key_points") or []) if str(k).strip()]

        if len(p1) >= 40 and len(p2) >= 40 and "{" not in p1 and "{" not in p2:
            task.teaching_paragraph_1 = p1
            task.teaching_paragraph_2 = p2
            if kps:
                task.expected_key_points = kps[:4]
            if task.source != "gemini":
                task.source = "gemini_lesson"
            task.slot_status = "READY"
            task.content_status = "READY" if task.source == "gemini" else "PARAGRAPHS_READY"
            db.commit()
            db.refresh(task)
        else:
            task.content_status = "FAILED"
            db.commit()
    except Exception as err:
        db.rollback()
        try:
            task.content_status = "FAILED"
            db.commit()
        except Exception:
            db.rollback()
        logger.warning(f"Gemini lesson generation failed for task {task.id}, keeping baseline lesson: {err}")

    return task


def generate_mcqs_with_gemini(
    db: Session,
    task: DailyLearningTask,
    provider_override: Optional[Any] = None,
) -> DailyLearningTask:
    """Generate 3 progressive MCQs (Easy, Medium, Hard) during the 90s study session."""
    if task.source == "gemini" and _is_valid_three_tier_mcqs(task.mcq_questions):
        if task.content_status != "READY":
            task.content_status = "READY"
            db.commit()
        return task

    from app.services.llm.factory import get_llm_provider

    if task.source not in ("gemini_lesson", "gemini"):
        task = generate_lesson_paragraphs_with_gemini(db, task, provider_override=provider_override)

    task.content_status = "QUESTIONS_GENERATING"
    db.commit()

    skill_name, category, subtopic, gaps_text = _task_context_fields(db, task)
    try:
        provider = provider_override or get_llm_provider(role="generation")
        prompt = (
            f"Skill: {skill_name} (Category: {category})\n"
            f"Weakness / Focus Topic: {subtopic}\n"
            f"Observed Interview Gaps: {gaps_text}\n"
            f"Lesson Focus: {task.task_family.replace('_', ' ')}\n\n"
            f"Lesson Paragraph 1:\n{task.teaching_paragraph_1}\n\n"
            f"Lesson Paragraph 2:\n{task.teaching_paragraph_2}\n\n"
            "Generate EXACTLY 3 multiple-choice questions strictly grounded in the lesson above and the candidate's gap, "
            "ordered in increasing difficulty:\n"
            "1) Question 1 (difficulty_tier='easy'): tests core concept / foundational understanding.\n"
            "2) Question 2 (difficulty_tier='medium'): tests practical application, debugging, or realistic behavior.\n"
            "3) Question 3 (difficulty_tier='hard'): tests subtle edge cases, failure modes, or architectural trade-offs.\n\n"
            "Return strict JSON with key 'mcq_questions' as an array of 3 objects, each having:\n"
            "- question: clear, unambiguous single question\n"
            "- options: array of EXACTLY 4 distinct, plausible options (no 'All of the above' / 'None of the above')\n"
            "- correct_index: integer 0..3 for the ONE correct option\n"
            "- difficulty_tier: 'easy' for item 0, 'medium' for item 1, 'hard' for item 2\n"
            "- explanation: 1-2 sentences explaining why the right option is correct and why the closest distractor is wrong."
        )
        result = provider.generate_structured(
            prompt=prompt,
            system_instruction=(
                "You are an expert technical assessment author. Create accurate, non-trivial MCQs "
                "with 4 plausible options, strictly 1 correct answer, and clear explanations."
            ),
            temperature=0.35,
            timeout=max(12.0, getattr(settings, "LLM_REQUEST_TIMEOUT", 20.0)),
        )
        parsed = _parse_llm_json(result)
        validated = _validate_and_normalize_mcqs(parsed.get("mcq_questions"), task.id)
        if validated is not None:
            task.mcq_questions = validated
            task.source = "gemini"
            task.slot_status = "READY"
            task.content_status = "READY"
            task.version = (task.version or 1) + 1
            task.normalized_hash = compute_normalized_hash(validated[0]["question"])
            db.commit()
            db.refresh(task)
        else:
            task.content_status = "FAILED"
            db.commit()
    except Exception as err:
        db.rollback()
        try:
            task.content_status = "FAILED"
            db.commit()
        except Exception:
            db.rollback()
        logger.warning(f"Gemini MCQ generation failed for task {task.id}, keeping existing MCQs: {err}")

    return task


def _run_lookahead_content_job(task_id: UUID, db_factory: Optional[Callable[[], Session]] = None) -> None:
    """Worker job generating paragraphs and 3 MCQs for an upcoming day's task."""
    from app.core.database import SessionLocal

    factory = db_factory or SessionLocal
    db = factory()
    try:
        task = db.query(DailyLearningTask).filter(DailyLearningTask.id == task_id).first()
        if task is None or task.status == "COMPLETED" or task.content_status == "READY":
            return
        if task.source not in ("gemini_lesson", "gemini"):
            task = generate_lesson_paragraphs_with_gemini(db, task)
        if task.source != "gemini" or not _is_valid_three_tier_mcqs(task.mcq_questions):
            generate_mcqs_with_gemini(db, task)
    except Exception as exc:
        logger.warning(f"Lookahead content generation failed for task {task_id}: {exc}")
    finally:
        db.close()


def schedule_task_content_generation(
    task_id: UUID,
    db_factory: Optional[Callable[[], Session]] = None,
) -> None:
    """Schedule non-blocking paragraph + MCQ generation for a task on the learning pool."""
    pool = _get_learning_upgrade_pool()
    pool.submit(_run_lookahead_content_job, task_id, db_factory)
