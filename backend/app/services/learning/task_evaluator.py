"""Fast active-check evaluator for daily 3-5 minute micro-learning tasks."""

import logging
import re
from typing import Any, Dict, List, Set, Tuple

import numpy as np

from app.core.config import settings
from app.models.learning import DailyLearningTask
from app.services.rag.embedding_service import embedding_service

logger = logging.getLogger(__name__)

_REFUSAL_PATTERNS = (
    r"^(?:i\s+don'?t\s+know|idk|no\s+idea|skip|pass|none|na|n/a|done|completed|ok|yes|test)\W*$",
    r"\b(?:skip\s+this|don'?t\s+remember|no\s+clue)\b",
)

_STOPWORDS: Set[str] = {
    "the", "and", "for", "with", "that", "this", "from", "into", "when", "what",
    "how", "why", "where", "your", "you", "are", "was", "were", "can", "will",
    "use", "used", "using", "about", "more", "than", "then", "also", "just",
}


def _content_tokens(text: str) -> Set[str]:
    words = re.findall(r"\b[a-z0-9_]{3,}\b", (text or "").lower())
    return {w for w in words if w not in _STOPWORDS}


def _jaccard(a: Set[str], b: Set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a.intersection(b)) / len(a.union(b))


def _cosine(vec_a: List[float], vec_b: List[float]) -> float:
    a = np.array(vec_a, dtype=np.float32)
    b = np.array(vec_b, dtype=np.float32)
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom <= 0.0:
        return 0.0
    return max(0.0, min(1.0, float(np.dot(a, b) / denom)))


class TaskEvaluator:
    """Evaluates student short explanations against task key points without blocking LLMs."""

    def evaluate_response(self, task: DailyLearningTask, user_response: str) -> Dict[str, Any]:
        """Score a short answer (0-100) and detect missing key points or empty/refusal inputs."""
        pass_threshold = getattr(settings, "LEARNING_TASK_PASS_SCORE", 55.0)
        cleaned = " ".join((user_response or "").strip().split())

        # 1. Anti-gaming deterministic gates
        words = cleaned.split()
        if len(cleaned) < 15 or len(words) < 4:
            return {
                "score": 0.0,
                "passed": False,
                "feedback": "Please write a brief 2-3 sentence explanation in your own words.",
                "missing_points": list(task.expected_key_points or []),
                "evaluator_provider": "rule_rubric",
            }

        lowered = cleaned.lower()
        if any(re.search(pat, lowered) for pat in _REFUSAL_PATTERNS):
            return {
                "score": 5.0,
                "passed": False,
                "feedback": "Take 2 minutes to review the brief above and explain the core idea in your own words.",
                "missing_points": list(task.expected_key_points or []),
                "evaluator_provider": "rule_rubric",
            }

        resp_tokens = _content_tokens(cleaned)
        prompt_tokens = _content_tokens(task.prompt_text or "")
        brief_tokens = _content_tokens(task.concept_brief or "")
        if _jaccard(resp_tokens, prompt_tokens) >= 0.85 or _jaccard(resp_tokens, brief_tokens) >= 0.85:
            return {
                "score": 10.0,
                "passed": False,
                "feedback": "Please explain the answer in your own words instead of copying the prompt or summary.",
                "missing_points": list(task.expected_key_points or []),
                "evaluator_provider": "rule_rubric",
            }

        # 2. Key-point lexical + semantic coverage
        key_points = [str(k).strip() for k in (task.expected_key_points or []) if str(k).strip()]
        reference_text = " ".join(
            part for part in [task.prompt_text or "", " ".join(key_points)] if part
        )

        semantic_score = 0.0
        used_provider = "rule_rubric"
        try:
            vecs = embedding_service.embed_texts([cleaned, reference_text])
            semantic_score = _cosine(vecs[0], vecs[1])
            used_provider = "fastembed_rubric"
        except Exception as err:
            logger.debug(f"Embedding fallback in TaskEvaluator: {err}")
            semantic_score = _jaccard(resp_tokens, _content_tokens(reference_text))

        covered_count = 0
        missing_points: List[str] = []
        if key_points:
            for kp in key_points:
                kp_tokens = _content_tokens(kp)
                overlap_ratio = (
                    len(resp_tokens.intersection(kp_tokens)) / len(kp_tokens)
                    if kp_tokens
                    else 0.0
                )
                if overlap_ratio >= 0.34 or semantic_score >= 0.65:
                    covered_count += 1
                else:
                    missing_points.append(kp)
            kp_ratio = covered_count / len(key_points)
        else:
            kp_ratio = min(1.0, semantic_score + 0.15)

        length_bonus = 10.0 if len(words) >= 12 else 4.0
        raw_score = (kp_ratio * 55.0) + (semantic_score * 35.0) + length_bonus
        final_score = round(max(0.0, min(100.0, raw_score)), 1)
        passed = final_score >= pass_threshold

        if passed:
            feedback = (
                "Clear explanation covering the key idea."
                if not missing_points
                else f"Passed. You could also mention: {', '.join(missing_points[:2])}."
            )
        else:
            feedback = (
                "Close, but cover these points in your answer: "
                + ", ".join(missing_points[:3] if missing_points else ["core mechanism and concrete example"])
            )

        return {
            "score": final_score,
            "passed": passed,
            "feedback": feedback,
            "missing_points": missing_points,
            "evaluator_provider": used_provider,
        }


task_evaluator = TaskEvaluator()
