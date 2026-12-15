"""
LLM-based Question Bank Generator

Generates high-quality technical interview questions using LLM with few-shot examples
from the 224 hand-written questions. Generates in batches of 10-15 per call.
"""
import json
import logging
import time
import hashlib
from pathlib import Path
from typing import Dict, List, Set, Optional, Any, Tuple
from collections import defaultdict

from app.services.llm.factory import get_llm_provider
from app.services.llm.base import BaseLLMProvider
from app.core.config import settings

logger = logging.getLogger(__name__)

# Configuration
BATCH_SIZE = 12  # Questions per LLM call (10-15)
MAX_LLM_CALLS = 4000  # Configurable cap
NEAR_DUPLICATE_THRESHOLD = 0.82  # FastEmbed similarity threshold


class LLMQuestionGenerator:
    """Generates questions using LLM with few-shot examples from hand-written questions."""
    
    def __init__(self, db, llm_provider: Optional[BaseLLMProvider] = None, force_mock: bool = False):
        self.db = db
        self.force_mock = force_mock
        self.llm_provider = llm_provider
        self.call_count = 0
        self.few_shot_examples = self._load_few_shot_examples()
        self.generated_hashes: Set[str] = set()
        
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
        
        # Difficulty rubric
        difficulty_rubric = {
            1: "Level 1 — Fundamentals (Understand): Core principles, definitions, foundational mechanics. Short, conceptual. Max 30 words.",
            2: "Level 2 — Application (Apply): Apply known concept to concrete situation in a project. Practical data flow. Max 35 words.",
            3: "Level 3 — Implementation (Build/Debug): Code mechanics, algorithms, data structures, edge cases, concurrency, debugging. Max 40 words.",
            4: "Level 4 — Architecture (Design/Evaluate): Component boundaries, scalability, reliability, security, async flows, trade-offs. Max 50 words.",
            5: "Level 5 — Advanced Depth (Analyze/Defend): Failure scenarios, cascading outages, network partitions, competing constraints, defend decisions. Max 55 words."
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
1. Each question MUST be answerable in 1-3 minutes by a student/fresh graduate
2. Each question MUST end with a question mark
3. Each question MUST be a SINGLE direct question (no stacked/multi-part questions)
4. Questions must be DISTINCT - probe different mechanisms, trade-offs, or failure modes
5. Include relevant technical concepts in "expected_concepts" (3-5 items)
6. Provide a brief "evaluation_rubric" with weight percentages
7. Vary "question_type" across: concept, scenario, debugging, code_reading, design
8. NO duplicate concepts or phrasing across the batch
9. Match the style and depth of the few-shot examples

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
    
    def _is_near_duplicate(self, question: str, existing_questions: List[str], threshold: float = NEAR_DUPLICATE_THRESHOLD) -> bool:
        """Check for near-duplicate using FastEmbed similarity."""
        # For now, use simple text similarity as fallback
        # In production, this would use FastEmbed embeddings
        normalized = self._normalize_question(question)
        for existing in existing_questions:
            existing_norm = self._normalize_question(existing)
            # Simple Jaccard similarity on words
            q_words = set(normalized.split())
            e_words = set(existing_norm.split())
            if not q_words or not e_words:
                continue
            intersection = len(q_words & e_words)
            union = len(q_words | e_words)
            if union > 0 and intersection / union >= threshold:
                return True
        return False
    
    def _validate_question(self, q: Dict, existing_questions: List[str]) -> Tuple[bool, str]:
        """Validate a generated question against quality gates."""
        question_text = q.get("question", "").strip()
        
        # Must end with ?
        if not question_text.endswith("?"):
            return False, "Question must end with question mark"
        
        # Reasonable length
        if len(question_text) < 20:
            return False, "Question too short"
        if len(question_text) > 300:
            return False, "Question too long"
        
        # Must be single question (not stacked)
        if question_text.count("?") > 1:
            return False, "Stacked/multi-part question not allowed"
        
        # Check exact dedupe
        q_hash = self._compute_hash(question_text)
        if q_hash in self.generated_hashes:
            return False, "Exact duplicate (hash match)"
        
        # Check near-duplicate
        if self._is_near_duplicate(question_text, existing_questions):
            return False, "Near-duplicate detected"
        
        # Check required fields
        required = ["question_id", "skill", "topic", "difficulty_level", "question_type", 
                   "question", "expected_concepts", "evaluation_rubric"]
        for field in required:
            if field not in q or not q[field]:
                return False, f"Missing required field: {field}"
        
        # Validate difficulty matches
        if q.get("difficulty_level") != int(q.get("difficulty_level", 0)):
            return False, "Invalid difficulty level"
        
        # Validate question_type
        valid_types = ["concept", "scenario", "debugging", "code_reading", "design", "Conceptual"]
        if q.get("question_type") not in valid_types:
            return False, f"Invalid question_type: {q.get('question_type')}"
        
        # Validate expected_concepts is a list with at least 1 item (2-6 preferred)
        concepts = q.get("expected_concepts", [])
        if not isinstance(concepts, list) or len(concepts) < 1:
            return False, "expected_concepts must be list with at least 1 item"
        if len(concepts) > 6:
            return False, "expected_concepts must have at most 6 items"
        
        return True, "OK"
    
    def generate_batch(self, skill: str, difficulty: int, needed: int, 
                       existing_questions: List[str]) -> List[Dict]:
        """Generate a batch of questions using LLM."""
        
        if self.call_count >= MAX_LLM_CALLS:
            logger.warning(f"LLM call cap reached ({MAX_LLM_CALLS}), stopping generation")
            return []
        
        system_prompt, user_prompt = self._build_prompt(skill, difficulty, needed, existing_questions)
        
        # Get LLM provider
        if self.llm_provider is None:
            try:
                provider = get_llm_provider(force_mock=self.force_mock, role="generation")
            except TypeError:
                provider = get_llm_provider(force_mock=self.force_mock)
        else:
            provider = self.llm_provider
        
        logger.info(f"LLM call #{self.call_count + 1}: Generating {needed} questions for {skill} L{difficulty}")
        
        try:
            result = provider.generate_structured(
                prompt=user_prompt,
                system_instruction=system_prompt,
                temperature=0.3,  # Slightly higher for diversity
                timeout=60.0
            )
            self.call_count += 1
            
            data = result.parsed_json
            # Handle both array and {candidates: [...]} formats, and single object
            if isinstance(data, dict):
                if "candidates" in data:
                    data = data["candidates"]
                elif "question" in data:
                    # Single question object returned (e.g., from mock provider)
                    data = [data]
                else:
                    logger.error(f"LLM returned unexpected dict format: {list(data.keys())}")
                    return []
            if not isinstance(data, list):
                logger.error(f"LLM returned non-array: {type(data)}")
                return []
            
            # Transform each question to expected format
            transformed = []
            for i, q in enumerate(data):
                if not isinstance(q, dict):
                    continue
                # Ensure all required fields are present
                transformed_q = {
                    "question_id": q.get("question_id") or f"{skill.upper().replace(' ', '_').replace('.', '')}_L{difficulty}_{int(time.time() * 1000) % 10000 + i:04d}",
                    "skill": q.get("skill") or skill,
                    "topic": q.get("topic") or "General",
                    "difficulty_level": q.get("difficulty_level") or q.get("difficulty") or difficulty,
                    "question_type": q.get("question_type") or "concept",
                    "question": q.get("question", "").strip(),
                    "expected_concepts": q.get("expected_concepts") or [skill.lower()],
                    "evaluation_rubric": q.get("evaluation_rubric") or {"technical_accuracy": 50, "conceptual_understanding": 50},
                    "is_active": q.get("is_active", True),
                    "source": "llm_generated",
                    "author": "IntervAI LLM Generator",
                }
                transformed.append(transformed_q)
            data = transformed
            
            # Validate each question
            valid_questions = []
            all_existing = existing_questions + [q.get("question", "") for q in valid_questions]
            
            for q in data:
                if not isinstance(q, dict):
                    continue
                valid, reason = self._validate_question(q, all_existing)
                if valid:
                    q_hash = self._compute_hash(q["question"])
                    self.generated_hashes.add(q_hash)
                    valid_questions.append(q)
                    all_existing.append(q["question"])
                    logger.debug(f"Accepted: {q['question'][:80]}...")
                else:
                    logger.debug(f"Rejected: {reason} - {q.get('question', '')[:80]}...")
            
            logger.info(f"LLM call #{self.call_count}: {len(valid_questions)}/{len(data)} questions passed quality gates")
            return valid_questions
            
        except Exception as e:
            logger.error(f"LLM generation failed: {e}")
            self.call_count += 1
            return []
    
    def generate_questions_for_skill_difficulty(self, skill: str, difficulty: int, 
                                                  target: int, existing_questions: List[str]) -> List[Dict]:
        """Generate questions until target is reached or max attempts."""
        generated = []
        max_batches = (target // BATCH_SIZE) + 3  # Allow some extra batches for rejections
        
        for batch_num in range(max_batches):
            current_count = len(generated)
            remaining = target - current_count
            
            if remaining <= 0:
                break
            
            batch_size = min(BATCH_SIZE, remaining + 2)  # Request slightly more to account for rejections
            
            logger.info(f"Batch {batch_num + 1}/{max_batches} for {skill} L{difficulty}: need {remaining} more")
            
            batch = self.generate_batch(skill, difficulty, batch_size, existing_questions + [q["question"] for q in generated])
            generated.extend(batch)
            
            # If we got very few valid questions, the LLM might be struggling
            if len(batch) < max(1, batch_size // 3):
                logger.warning(f"Low acceptance rate for {skill} L{difficulty}, stopping early")
                break
        
        return generated[:target]


def create_llm_generator(db, force_mock: bool = False) -> LLMQuestionGenerator:
    """Factory function to create LLM question generator."""
    return LLMQuestionGenerator(db, force_mock=force_mock)
