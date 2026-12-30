"""
LLM-based Question Bank Generator

Generates high-quality technical interview questions using LLM with few-shot examples
from the 224 hand-written questions. Generates in batches of 10-15 per call.
"""
import json
import logging
import re
import time
import hashlib
from pathlib import Path
from typing import Dict, List, Set, Optional, Any, Tuple
from collections import defaultdict

from app.core.canonicalizer import normalize_skill_key
from app.services.llm.factory import get_llm_provider
from app.services.llm.base import BaseLLMProvider
from app.core.config import settings

logger = logging.getLogger(__name__)

# Defaults read from settings so nothing is hardcoded in generation logic
BATCH_SIZE = settings.SEED_BATCH_SIZE
MAX_LLM_CALLS = settings.SEED_MAX_LLM_CALLS
NEAR_DUPLICATE_THRESHOLD = settings.SEED_NEAR_DUPLICATE_THRESHOLD


class LLMQuestionGenerator:
    """Generates questions using LLM with few-shot examples from hand-written questions."""
    
    def __init__(
        self,
        db,
        llm_provider: Optional[BaseLLMProvider] = None,
        force_mock: bool = False,
        max_calls: Optional[int] = None,
        batch_size: Optional[int] = None,
        max_words: Optional[int] = None,
        min_key_points: Optional[int] = None,
    ):
        self.db = db
        self.force_mock = force_mock
        self.llm_provider = llm_provider
        self.call_count = 0
        self.max_calls = settings.SEED_MAX_LLM_CALLS if max_calls is None else max_calls
        self.batch_size = settings.SEED_BATCH_SIZE if batch_size is None else batch_size
        self.max_words = settings.SEED_MAX_WORDS if max_words is None else max_words
        self.min_key_points = settings.SEED_MIN_KEY_POINTS if min_key_points is None else min_key_points
        self.few_shot_examples = self._load_few_shot_examples()
        self.generated_hashes: Set[str] = set()
        self._embed_model = None
        self._embed_checked = False
        self._embedding_cache: Dict[str, Any] = {}
        
    def _load_few_shot_examples(self) -> List[Dict]:
        """Load the 224 hand-written questions as few-shot examples."""
        seed_path = Path(__file__).parent.parent / "resources" / "question_bank_seed.json"
        with open(seed_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data.get("questions", [])
    
    def _get_few_shot_for_skill_difficulty(self, skill: str, difficulty: int, count: int = 5) -> List[Dict]:
        """Get few-shot examples for a specific skill and difficulty."""
        examples = [
            ex for ex in self.few_shot_examples
            if ex.get("skill", "").lower() == skill.lower() and ex.get("difficulty_level") == difficulty
        ]
        # If not enough for this skill, use same difficulty from other skills
        if len(examples) < count:
            other_examples = [
                ex for ex in self.few_shot_examples
                if ex.get("difficulty_level") == difficulty and ex.get("skill", "").lower() != skill.lower()
            ]
            examples.extend(other_examples[:count - len(examples)])
        return examples[:count]
    
    def _build_prompt(self, skill: str, difficulty: int, needed: int, existing_questions: List[str]) -> Tuple[str, str]:
        """Build system and user prompts for LLM generation."""
        
        # Get few-shot examples
        few_shot = self._get_few_shot_for_skill_difficulty(skill, difficulty, count=5)
        
        # Difficulty rubric calibrated for students and 2-3 minute answers
        difficulty_rubric = {
            1: f"Level 1 — Fundamentals (Understand): Core principles, definitions, foundational mechanics. Max {min(30, self.max_words)} words.",
            2: f"Level 2 — Application (Apply): Apply a known concept to a concrete student project scenario. Max {min(35, self.max_words)} words.",
            3: f"Level 3 — Implementation (Build/Debug): Code mechanics, edge cases, debugging, practical data flow. Max {min(40, self.max_words)} words.",
            4: f"Level 4 — Architecture (Design/Evaluate): Component boundaries, scalability, reliability, security, trade-offs. Max {self.max_words} words.",
            5: f"Level 5 — Advanced Depth (Analyze/Defend): Failure scenarios, competing constraints, defend decisions. Max {self.max_words} words.",
        }
        
        # Question type guidance
        type_guidance = """
Question types to mix (don't use only one type):
- concept: Core principle or definition
- scenario: Practical situation requiring decision
- debugging: Find/fix a problem
- code_reading: Analyze a code snippet or pattern
- design: Design a system or component
Avoid plain definition trivia as the majority."""
        
        system_prompt = f"""You are an expert technical interviewer creating questions for IntervAI's question bank.

Generate {needed} distinct technical interview questions for skill: {skill}, difficulty: {difficulty}.

{difficulty_rubric.get(difficulty, "")}

{type_guidance}

CRITICAL RULES:
1. Each question MUST be calibrated for engineering students/fresh graduates and answerable in 2-3 minutes
2. Each question MUST be at most {self.max_words} words and end with a single question mark
3. Each question MUST be a SINGLE direct question (no stacked/multi-part questions, no placeholders)
4. Questions must be DISTINCT - probe different mechanisms, trade-offs, or failure modes
5. Include 2-5 concise bullet strings in "key_points" describing what a strong 2-3 minute answer must cover
6. Include relevant technical concepts in "expected_concepts" (2-5 items)
7. Provide a brief "evaluation_rubric" with weight percentages
8. Vary "question_type" across: concept, scenario, debugging, code_reading, design
9. NO duplicate concepts or phrasing across the batch
10. Match the style and depth of the few-shot examples

FEW-SHOT EXAMPLES (style reference only - generate NEW questions for {skill}):

You MUST return a JSON array with exactly {needed} candidates. Each candidate is an object with the required fields.
"""
        
        # Add few-shot examples
        for i, ex in enumerate(few_shot, 1):
            system_prompt += f"""

Example {i}:
- skill: {ex.get('skill')}
- difficulty: {ex.get('difficulty_level')}
- type: {ex.get('question_type')}
- question: {ex.get('question')}
- concepts: {ex.get('expected_concepts')}
- rubric: {ex.get('evaluation_rubric')}"""
        
        # Existing questions to avoid
        if existing_questions:
            system_prompt += f"\n\nEXISTING QUESTIONS TO AVOID (do not duplicate concepts):"
            for q in existing_questions[:20]:  # Limit to avoid token overflow
                system_prompt += f"\n- {q}"
        
        system_prompt += f"""

OUTPUT FORMAT: Return ONLY a valid JSON array of {needed} objects:
[
  {{
    "question_id": "SKILL_L{difficulty}_XXXX",
    "skill": "{skill}",
    "topic": "Topic Name",
    "difficulty_level": {difficulty},
    "question_type": "concept|scenario|debugging|code_reading|design",
    "question": "Your question here?",
    "key_points": ["Key point 1", "Key point 2", "Key point 3"],
    "expected_concepts": ["concept1", "concept2", "concept3"],
    "evaluation_rubric": {{"technical_accuracy": 50, "conceptual_understanding": 50}},
    "is_active": true,
    "source": "llm_generated",
    "author": "IntervAI LLM Generator"
  }},
  ...
]"""
        
        user_prompt = f"Generate {needed} candidate questions for {skill} Level {difficulty} following the style of the examples. Return a JSON array of candidates."
        
        return system_prompt, user_prompt
    
    def _normalize_question(self, question: str) -> str:
        """Normalize question for dedupe comparison."""
        import re
        cleaned = question.lower().strip()
        cleaned = re.sub(r'[^\w\s]', ' ', cleaned)
        cleaned = re.sub(r'\s+', ' ', cleaned)
        return cleaned
    
    def _compute_hash(self, question: str) -> str:
        """Compute normalized hash for exact dedupe."""
        normalized = self._normalize_question(question)
        return hashlib.sha256(normalized.encode()).hexdigest()[:16]
    
    def _get_embed_model(self):
        """Lazily load FastEmbed model for near-duplicate checks when available."""
        if not self._embed_checked:
            self._embed_checked = True
            try:
                from fastembed import TextEmbedding
                self._embed_model = TextEmbedding(model_name=settings.EMBEDDING_MODEL)
            except Exception as exc:
                logger.warning(f"FastEmbed unavailable ({exc}); falling back to Jaccard near-dup check")
                self._embed_model = None
        return self._embed_model

    def _get_embedding(self, text: str):
        cached = self._embedding_cache.get(text)
        if cached is not None:
            return cached
        model = self._get_embed_model()
        if model is None:
            return None
        vec = list(model.embed([text]))[0]
        self._embedding_cache[text] = vec
        return vec

    @staticmethod
    def _cosine_similarity(vec_a, vec_b) -> float:
        dot = float(sum(a * b for a, b in zip(vec_a, vec_b)))
        norm_a = float(sum(a * a for a in vec_a) ** 0.5)
        norm_b = float(sum(b * b for b in vec_b) ** 0.5)
        if norm_a == 0.0 or norm_b == 0.0:
            return 0.0
        return dot / (norm_a * norm_b)

    def _is_near_duplicate(self, question: str, existing_questions: List[str], threshold: Optional[float] = None) -> bool:
        """Check for near-duplicate using FastEmbed cosine similarity (Jaccard fallback)."""
        cutoff = settings.SEED_NEAR_DUPLICATE_THRESHOLD if threshold is None else threshold
        if not existing_questions:
            return False

        q_vec = self._get_embedding(question)
        if q_vec is not None:
            for existing in existing_questions:
                e_vec = self._get_embedding(existing)
                if e_vec is not None and self._cosine_similarity(q_vec, e_vec) >= cutoff:
                    return True
            return False

        normalized = self._normalize_question(question)
        q_words = set(normalized.split())
        if not q_words:
            return False
        for existing in existing_questions:
            e_words = set(self._normalize_question(existing).split())
            if not e_words:
                continue
            intersection = len(q_words & e_words)
            union = len(q_words | e_words)
            if union > 0 and intersection / union >= cutoff:
                return True
        return False
    
    def _validate_question(self, q: Dict, existing_questions: List[str]) -> Tuple[bool, str]:
        """Validate a generated question against student/2-3min quality gates."""
        question_text = q.get("question", "").strip()
        
        # Must end with ? and contain no unresolved placeholders or malformed punctuation
        if not question_text.endswith("?"):
            return False, "Question must end with question mark"
        if re.search(r"\{[a-zA-Z0-9_]+\}", question_text):
            return False, "Unresolved placeholder"
        if re.search(r"[.!]{2,}|\.\?|!\?|\?\?", question_text):
            return False, "Malformed punctuation"
        if question_text.count("?") != 1:
            return False, "Stacked/multi-part question not allowed"
        
        word_count = len(question_text.split())
        if word_count < 8:
            return False, f"Question too short ({word_count} words)"
        if word_count > self.max_words:
            return False, f"Question too long ({word_count} words, max {self.max_words})"
        
        # Check exact dedupe
        q_hash = self._compute_hash(question_text)
        if q_hash in self.generated_hashes:
            return False, "Exact duplicate (hash match)"
        
        # Check near-duplicate
        if self._is_near_duplicate(question_text, existing_questions):
            return False, "Near-duplicate detected"
        
        # Check required fields including key_points
        required = [
            "question_id",
            "skill",
            "topic",
            "difficulty_level",
            "question_type",
            "question",
            "key_points",
            "expected_concepts",
            "evaluation_rubric",
        ]
        for field in required:
            if field not in q or not q[field]:
                return False, f"Missing required field: {field}"
        
        # Validate key_points
        key_points = q.get("key_points", [])
        if not isinstance(key_points, list) or len(key_points) < self.min_key_points:
            return False, f"key_points must contain at least {self.min_key_points} items"
        if any(not isinstance(kp, str) or len(kp.strip()) < 4 for kp in key_points):
            return False, "key_points entries must be meaningful strings"
        
        # Validate difficulty matches
        if q.get("difficulty_level") != int(q.get("difficulty_level", 0)):
            return False, "Invalid difficulty level"
        
        # Validate question_type
        valid_types = ["concept", "scenario", "debugging", "code_reading", "design", "Conceptual"]
        if q.get("question_type") not in valid_types:
            return False, f"Invalid question_type: {q.get('question_type')}"
        
        # Validate expected_concepts is a list with 1-6 items
        concepts = q.get("expected_concepts", [])
        if not isinstance(concepts, list) or len(concepts) < 1:
            return False, "expected_concepts must be list with at least 1 item"
        if len(concepts) > 6:
            return False, "expected_concepts must have at most 6 items"
        
        return True, "OK"
    
    def generate_batch(self, skill: str, difficulty: int, needed: int, 
                       existing_questions: List[str]) -> List[Dict]:
        """Generate a batch of questions using LLM."""
        
        if self.call_count >= self.max_calls:
            logger.warning(f"LLM call cap reached ({self.max_calls}), stopping generation")
            return []
        
        norm_skill = normalize_skill_key(skill)
        system_prompt, user_prompt = self._build_prompt(norm_skill, difficulty, needed, existing_questions)
        
        # Get LLM provider
        if self.llm_provider is None:
            try:
                provider = get_llm_provider(force_mock=self.force_mock, role="generation")
            except TypeError:
                provider = get_llm_provider(force_mock=self.force_mock)
        else:
            provider = self.llm_provider
        
        logger.info(f"LLM call #{self.call_count + 1}/{self.max_calls}: Generating {needed} questions for {norm_skill} L{difficulty}")
        
        try:
            result = provider.generate_structured(
                prompt=user_prompt,
                system_instruction=system_prompt,
                temperature=0.3,
                timeout=60.0
            )
            self.call_count += 1
            
            data = result.parsed_json
            if isinstance(data, dict):
                # Accept any object wrapper whose value is a list (e.g. {"questions": [...]} or {"candidates": [...]})
                if isinstance(data.get("candidates"), list):
                    data = data["candidates"]
                elif isinstance(data.get("questions"), list):
                    data = data["questions"]
                elif "question" in data:
                    data = [data]
                else:
                    first_list = next((v for v in data.values() if isinstance(v, list)), None)
                    if first_list is not None:
                        data = first_list
                    else:
                        logger.error(f"LLM returned unexpected dict format: {list(data.keys())}")
                        return []
            if not isinstance(data, list):
                logger.error(f"LLM returned non-array: {type(data)}")
                return []
            
            transformed = []
            slug = re.sub(r"[^A-Z0-9]+", "_", norm_skill.upper()).strip("_") or "SKILL"
            for i, q in enumerate(data):
                if not isinstance(q, dict):
                    continue
                q_text = str(q.get("question", "")).strip()
                q_hash = self._compute_hash(q_text)
                raw_kp = q.get("key_points") if isinstance(q.get("key_points"), list) else []
                clean_kp = [str(item).strip() for item in raw_kp if str(item).strip()][:5]
                raw_concepts = q.get("expected_concepts") if isinstance(q.get("expected_concepts"), list) else []
                clean_concepts = [str(item).strip() for item in raw_concepts if str(item).strip()][:6]
                transformed_q = {
                    "question_id": f"{slug[:24]}_L{difficulty}_{q_hash[:10]}",
                    "skill": norm_skill,
                    "topic": str(q.get("topic") or "General").strip(),
                    "difficulty_level": difficulty,
                    "question_type": str(q.get("question_type") or "concept").strip(),
                    "question": q_text,
                    "key_points": clean_kp,
                    "expected_concepts": clean_concepts,
                    "evaluation_rubric": q.get("evaluation_rubric") or {"technical_accuracy": 50, "conceptual_understanding": 50},
                    "is_active": True,
                    "source": "llm_generated",
                    "author": "IntervAI LLM Generator",
                }
                transformed.append(transformed_q)
            data = transformed
            
            valid_questions = []
            all_existing = list(existing_questions)
            
            rejection_reasons: Dict[str, int] = defaultdict(int)
            for q in data:
                valid, reason = self._validate_question(q, all_existing)
                if valid:
                    q_hash = self._compute_hash(q["question"])
                    self.generated_hashes.add(q_hash)
                    valid_questions.append(q)
                    all_existing.append(q["question"])
                else:
                    rejection_reasons[reason] += 1
                    logger.debug(f"Rejected ({reason}): {q.get('question', '')[:80]}")
            
            if rejection_reasons:
                logger.info(f"Rejection breakdown: {dict(rejection_reasons)}")
            logger.info(f"LLM call #{self.call_count}: {len(valid_questions)}/{len(data)} questions passed quality gates")
            return valid_questions
            
        except Exception as e:
            logger.error(f"LLM generation failed: {e}")
            self.call_count += 1
            return []
    
    def generate_questions_for_skill_difficulty(self, skill: str, difficulty: int, 
                                                  target: int, existing_questions: List[str]) -> List[Dict]:
        """Generate questions until target is reached, max batches, or call cap."""
        generated = []
        max_batches = (target // max(1, self.batch_size)) + 3
        
        for batch_num in range(max_batches):
            if self.call_count >= self.max_calls:
                break
            current_count = len(generated)
            remaining = target - current_count
            if remaining <= 0:
                break
            
            batch_size = min(self.batch_size, remaining + 2)
            logger.info(f"Batch {batch_num + 1}/{max_batches} for {skill} L{difficulty}: need {remaining} more")
            
            batch = self.generate_batch(skill, difficulty, batch_size, existing_questions + [q["question"] for q in generated])
            generated.extend(batch)
            
            if len(batch) < max(1, batch_size // 3):
                logger.warning(f"Low acceptance rate for {skill} L{difficulty}, stopping early")
                break
        
        return generated[:target]


def create_llm_generator(
    db,
    force_mock: bool = False,
    max_calls: Optional[int] = None,
    batch_size: Optional[int] = None,
    max_words: Optional[int] = None,
    min_key_points: Optional[int] = None,
) -> LLMQuestionGenerator:
    """Factory function to create LLM question generator."""
    return LLMQuestionGenerator(
        db,
        force_mock=force_mock,
        max_calls=max_calls,
        batch_size=batch_size,
        max_words=max_words,
        min_key_points=min_key_points,
    )
