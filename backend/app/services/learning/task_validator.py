"""Validation, normalized hashing, and semantic dedupe for daily micro-tasks."""

import hashlib
import logging
import re
from typing import List, Optional, Set, Tuple

import numpy as np

from app.core.config import settings
from app.models.learning import DailyLearningTask
from app.services.rag.embedding_service import embedding_service

logger = logging.getLogger(__name__)

LEARNING_TASK_FAMILIES: Tuple[str, ...] = (
    "core_mechanism",
    "practical_usage",
    "edge_case_debug",
    "data_schema_query",
    "architecture_tradeoff",
    "project_gap_repair",
)


def compute_normalized_hash(prompt_text: str) -> str:
    """Compute stable SHA-256 hash over lowercase normalized prompt text."""
    normalized = " ".join((prompt_text or "").lower().split()).rstrip("?.! ")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _lexical_similarity(text_a: str, text_b: str) -> float:
    tokens_a = set(re.findall(r"\b\w{2,}\b", (text_a or "").lower()))
    tokens_b = set(re.findall(r"\b\w{2,}\b", (text_b or "").lower()))
    if not tokens_a or not tokens_b:
        return 0.0
    overlap = len(tokens_a.intersection(tokens_b))
    return (2.0 * overlap) / (len(tokens_a) + len(tokens_b))


def _cosine_similarity(vec_a: List[float], vec_b: List[float]) -> float:
    a = np.array(vec_a, dtype=np.float32)
    b = np.array(vec_b, dtype=np.float32)
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom <= 0.0:
        return 0.0
    return float(np.dot(a, b) / denom)


def validate_task_prompt_structure(
    text: str,
    existing_hashes: Optional[Set[str]] = None,
    max_words: Optional[int] = None,
) -> Tuple[bool, str]:
    """Validate plain-English readability, 35-word cap, single question, and exact dedupe."""
    hard_max = max_words if max_words is not None else getattr(settings, "LEARNING_MAX_PROMPT_WORDS", 35)
    cleaned = " ".join((text or "").strip().split())
    if not cleaned:
        return False, "Prompt text is empty"
    if re.search(r"\{[a-zA-Z0-9_]+\}", cleaned):
        return False, "Unresolved template placeholder"
    if re.search(r"[.!]{2,}|\.\?|!\?|\?\?", cleaned):
        return False, "Malformed punctuation"
    if cleaned.count("?") != 1 or not cleaned.endswith("?"):
        return False, "Prompt must end with a single '?'"

    sentence_parts = [s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if s.strip()]
    if len(sentence_parts) > 2:
        return False, f"Too many sentences ({len(sentence_parts)}, max 2)"

    lower_text = cleaned.lower()
    clause_markers = len(
        re.findall(r"\b(?:while|whereas|furthermore|additionally|ensuring|maintaining)\b", lower_text)
    )
    body_after_intro = re.sub(r"^in\s+[^,]+,\s*", "", lower_text)
    if clause_markers >= 2 or body_after_intro.count(",") >= 3:
        return False, "Too many stacked clauses; keep phrasing simple"

    word_count = len(cleaned.split())
    if word_count < 6:
        return False, f"Too short ({word_count} words)"
    if word_count > hard_max:
        return False, f"Too long ({word_count} words, max {hard_max})"

    prompt_hash = compute_normalized_hash(cleaned)
    if existing_hashes and prompt_hash in existing_hashes:
        return False, "Exact or normalized duplicate prompt"

    return True, ""


def get_task_prompt_text(task: DailyLearningTask) -> str:
    """Return the canonical text prompt for deduplication/similarity checks."""
    mcqs = getattr(task, "mcq_questions", None) or []
    if isinstance(mcqs, list) and mcqs:
        first = mcqs[0]
        if isinstance(first, dict) and first.get("question"):
            return str(first["question"]).strip()
    legacy_prompt = getattr(task, "prompt_text", None)
    if isinstance(legacy_prompt, str) and legacy_prompt.strip():
        return legacy_prompt.strip()
    return (getattr(task, "title", None) or "").strip()


def check_semantic_duplicate_for_skill(
    prompt_text: str,
    past_skill_tasks: List[DailyLearningTask],
    threshold: Optional[float] = None,
) -> Tuple[bool, Optional[List[float]], float]:
    """Compare candidate prompt against the user's recent tasks for that skill_id."""
    sim_limit = (
        threshold
        if threshold is not None
        else getattr(settings, "LEARNING_DUPLICATE_SIMILARITY_THRESHOLD", 0.80)
    )
    history_cap = getattr(settings, "LEARNING_SIMILARITY_HISTORY_LIMIT", 10)
    recent_tasks = past_skill_tasks[:history_cap]
    if not recent_tasks:
        try:
            vec = embedding_service.embed_query(prompt_text)
        except Exception as err:
            logger.debug(f"Embedding unavailable while checking empty skill history: {err}")
            vec = None
        return False, vec, 0.0

    cand_vec: Optional[List[float]] = None
    try:
        cand_vec = embedding_service.embed_query(prompt_text)
    except Exception as err:
        logger.warning(f"Embedding service failed during learning dedupe; using lexical fallback: {err}")

    max_sim = 0.0
    if cand_vec is not None:
        missing_texts: List[str] = []
        missing_tasks: List[DailyLearningTask] = []
        active_model = embedding_service.model_name
        for task in recent_tasks:
            if task.embedding and task.embedding_model == active_model:
                sim = _cosine_similarity(cand_vec, task.embedding)
                if sim > max_sim:
                    max_sim = sim
            else:
                missing_texts.append(get_task_prompt_text(task))
                missing_tasks.append(task)

        if missing_texts:
            try:
                vecs = (
                    [embedding_service.embed_query(missing_texts[0])]
                    if len(missing_texts) == 1
                    else embedding_service.embed_texts(missing_texts)
                )
                for task, vec in zip(missing_tasks, vecs):
                    task.embedding = vec
                    task.embedding_model = active_model
                    sim = _cosine_similarity(cand_vec, vec)
                    if sim > max_sim:
                        max_sim = sim
            except Exception as err:
                logger.warning(f"Batch embedding fallback during learning dedupe: {err}")
                for task in missing_tasks:
                    lex = _lexical_similarity(prompt_text, get_task_prompt_text(task))
                    if lex > max_sim:
                        max_sim = lex
    else:
        for task in recent_tasks:
            lex = _lexical_similarity(prompt_text, get_task_prompt_text(task))
            if lex > max_sim:
                max_sim = lex

    return max_sim >= sim_limit, cand_vec, round(max_sim, 4)
