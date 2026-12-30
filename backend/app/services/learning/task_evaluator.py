"""Fast active-check evaluator for daily 3-5 minute micro-learning tasks."""

import json
import logging
import re
from typing import Any, Dict, List, Optional, Set

import numpy as np

from app.core.config import settings
from app.models.learning import DailyLearningTask
from app.services.learning.task_validator import get_task_prompt_text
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
        task_prompt = get_task_prompt_text(task)
        task_brief = f"{task.teaching_paragraph_1 or ''} {task.teaching_paragraph_2 or ''}".strip()
        prompt_tokens = _content_tokens(task_prompt)
        brief_tokens = _content_tokens(task_brief)
        if _jaccard(resp_tokens, prompt_tokens) >= 0.85 or (brief_tokens and _jaccard(resp_tokens, brief_tokens) >= 0.85):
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
            part for part in [task_prompt, " ".join(key_points)] if part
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

    def _generate_gemini_mcq_feedback(
        self,
        task: DailyLearningTask,
        mcq_results: List[Dict[str, Any]],
        correct_count: int,
        score: float,
        provider_override: Optional[Any] = None,
    ) -> Optional[Dict[str, Any]]:
        """Use Gemini evaluation provider to synthesize personalized diagnostic feedback."""
        try:
            from app.services.llm.factory import get_llm_provider

            provider = provider_override or get_llm_provider(role="evaluation")
            summary_lines = []
            for item in mcq_results:
                tier = (item.get("difficulty_tier") or "medium").upper()
                status = "CORRECT" if item.get("is_correct") else "INCORRECT"
                summary_lines.append(
                    f"Q{item['question_index'] + 1} [{tier}] ({status}): {item['question']}\n"
                    f"  User picked: {item['user_answer']}\n"
                    f"  Correct answer: {item['correct_answer']}"
                )

            prompt = (
                f"Lesson Title: {task.title}\n"
                f"Task Family: {task.task_family}\n"
                f"Score: {correct_count}/{len(mcq_results)} ({score}%)\n\n"
                "Candidate MCQ Breakdown:\n"
                + "\n".join(summary_lines)
                + "\n\nReturn strict JSON with keys:\n"
                "- feedback: 2 concise diagnostic sentences noting which difficulty tiers "
                "(Easy/Medium/Hard) were mastered vs missed and what exact concept to review.\n"
                "- missing_points: array of 0-3 short actionable phrases for missed questions (empty array if 3/3)."
            )
            result = provider.generate_structured(
                prompt=prompt,
                system_instruction=(
                    "You are an expert technical coach evaluating a candidate's daily micro-learning check. "
                    "Be concrete, accurate, and concise."
                ),
                temperature=0.2,
                timeout=max(25.0, getattr(settings, "LLM_REQUEST_TIMEOUT", 20.0)),
            )
            parsed = result.parsed_json if isinstance(getattr(result, "parsed_json", None), dict) else {}
            if not parsed and getattr(result, "raw_content", None):
                parsed = json.loads(result.raw_content)
            fb = " ".join(str(parsed.get("feedback") or "").split())
            pts = [str(p).strip() for p in (parsed.get("missing_points") or []) if str(p).strip()]
            if fb:
                return {"feedback": fb, "missing_points": pts[:4]}
        except Exception as err:
            logger.warning(f"Gemini MCQ evaluation fallback for task {task.id}: {err}")
        return None

    def evaluate_mcq_response(
        self,
        task: DailyLearningTask,
        mcq_answers: List[Dict],
        provider_override: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Evaluate 3 progressive MCQs against known answers + synthesize Gemini diagnostic feedback."""
        mcq_questions = task.mcq_questions or []
        if not mcq_questions:
            return {
                "score": 0.0,
                "passed": False,
                "feedback": "No MCQ questions found for this task.",
                "missing_points": [],
                "evaluator_provider": "mcq_rubric",
                "mcq_results": [],
            }

        total_questions = len(mcq_questions)
        correct_count = 0
        mcq_results = []
        missing_points = []

        # Build answer map from user response
        answer_map = {}
        for ans in mcq_answers:
            if isinstance(ans, dict) and "question_index" in ans and "selected_option" in ans:
                answer_map[int(ans["question_index"])] = int(ans["selected_option"])

        default_tiers = ("easy", "medium", "hard")
        for idx, mcq in enumerate(mcq_questions):
            correct_idx = mcq.get("correct_index", 0)
            user_idx = answer_map.get(idx, -1)
            is_correct = (user_idx == correct_idx)
            tier = mcq.get("difficulty_tier") or default_tiers[min(idx, 2)]

            if is_correct:
                correct_count += 1

            explanation = mcq.get("explanation", "")
            options = mcq.get("options", [])
            correct_option_text = options[correct_idx] if 0 <= correct_idx < len(options) else "N/A"
            user_option_text = options[user_idx] if 0 <= user_idx < len(options) else "Not answered"

            mcq_results.append({
                "question_index": idx,
                "question": mcq.get("question", ""),
                "user_answer": user_option_text,
                "correct_answer": correct_option_text,
                "is_correct": is_correct,
                "explanation": explanation,
                "difficulty_tier": tier,
            })

            if not is_correct:
                missing_points.append(f"Q{idx + 1} ({tier}): {explanation}")

        score = round((correct_count / total_questions) * 100, 1) if total_questions > 0 else 0.0
        pass_threshold = getattr(settings, "LEARNING_TASK_PASS_SCORE", 55.0)
        passed = score >= pass_threshold

        evaluator_provider = "mcq_rubric"
        if passed:
            if correct_count == total_questions:
                feedback = "Perfect! You mastered Easy, Medium, and Hard questions."
            else:
                feedback = f"Good job! {correct_count}/{total_questions} correct. Review the missed concepts below."
        else:
            feedback = f"Keep practicing! {correct_count}/{total_questions} correct. Review the explanations and consider retrying."

        gemini_eval = self._generate_gemini_mcq_feedback(
            task=task,
            mcq_results=mcq_results,
            correct_count=correct_count,
            score=score,
            provider_override=provider_override,
        )
        if gemini_eval is not None:
            feedback = gemini_eval["feedback"]
            if gemini_eval["missing_points"]:
                missing_points = gemini_eval["missing_points"]
            evaluator_provider = "gemini_mcq"

        return {
            "score": score,
            "passed": passed,
            "feedback": feedback,
            "missing_points": missing_points,
            "evaluator_provider": evaluator_provider,
            "mcq_results": mcq_results,
        }


task_evaluator = TaskEvaluator()