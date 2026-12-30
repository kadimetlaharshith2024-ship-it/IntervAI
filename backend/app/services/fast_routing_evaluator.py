"""
Fast Routing Evaluation Service

Provides lightweight, fast evaluation of candidate answers to drive adaptive
next-question selection. Runs in ~2-3s with embedding-similarity fallback.
"""
import logging
import time
import json
import re
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass
from enum import Enum

from app.services.llm.factory import get_llm_provider
from app.services.llm.base import BaseLLMProvider
from app.core.config import settings

logger = logging.getLogger(__name__)


class RoutingAction(str, Enum):
    """Action to take based on routing evaluation."""
    HARDER = "harder"
    SAME = "same"
    EASIER = "easier"
    PROBE_WEAK_AREA = "probe_weak_area"
    NEW_SKILL = "new_skill"


@dataclass
class RoutingResult:
    """Result of fast routing evaluation."""
    score: float  # 0-10 scale
    key_points_covered: List[str]
    key_points_missed: List[str]
    action: RoutingAction
    confidence: float  # 0.0-1.0
    reasoning: str
    latency_ms: float
    fallback_used: bool = False


class FastRoutingEvaluator:
    """
    Fast routing evaluation for adaptive next-question selection.
    
    Runs a short prompt with a small/fast model, ~2-3s timeout.
    Falls back to FastEmbed similarity against key_points on timeout/failure.
    """
    
    def __init__(
        self, 
        llm_provider: Optional[BaseLLMProvider] = None,
        force_mock: bool = False,
        timeout_seconds: float = 3.0,
        embedding_threshold: float = 0.75
    ):
        self.llm_provider = llm_provider
        self.force_mock = force_mock
        self.timeout_seconds = timeout_seconds
        self.embedding_threshold = embedding_threshold
        
        # Lazy-load FastEmbed for fallback
        self._embedding_model = None
    
    def _get_embedding_model(self):
        """Lazy-load FastEmbed model for similarity fallback."""
        if self._embedding_model is None:
            try:
                from fastembed import TextEmbedding
                self._embedding_model = TextEmbedding(model_name="BAAI/bge-small-en-v1.5")
            except Exception as e:
                logger.warning(f"Could not load FastEmbed model: {e}")
                self._embedding_model = False  # Mark as unavailable
        return self._embedding_model
    
    def _compute_embedding_similarity(self, text1: str, text2: str) -> float:
        """Compute cosine similarity between two texts using FastEmbed."""
        model = self._get_embedding_model()
        if model is False:
            return 0.0
        
        try:
            embeddings = list(model.embed([text1, text2]))
            if len(embeddings) == 2:
                import numpy as np
                vec1 = np.array(embeddings[0])
                vec2 = np.array(embeddings[1])
                dot = np.dot(vec1, vec2)
                norm1 = np.linalg.norm(vec1)
                norm2 = np.linalg.norm(vec2)
                if norm1 > 0 and norm2 > 0:
                    return float(dot / (norm1 * norm2))
        except Exception as e:
            logger.debug(f"Embedding similarity failed: {e}")
        return 0.0
    
    def _extract_key_points(self, question: Dict[str, Any]) -> List[str]:
        """Extract key points from question data."""
        key_points = []
        if "expected_concepts" in question:
            key_points.extend(question["expected_concepts"])
        if "key_points" in question:
            key_points.extend(question["key_points"])
        if "evaluation_rubric" in question and isinstance(question["evaluation_rubric"], dict):
            key_points.extend(list(question["evaluation_rubric"].keys()))
        return key_points
    
    def _build_routing_prompt(
        self, 
        question: Dict[str, Any], 
        answer: str,
        key_points: List[str]
    ) -> Tuple[str, str]:
        """Build system and user prompts for fast routing evaluation."""
        
        system_prompt = """You are a fast routing evaluator for an adaptive interview system.
Your job: quickly assess a candidate's answer and return a routing decision.

OUTPUT FORMAT (JSON only):
{
  "score": 0-10,
  "key_points_covered": ["concept1", "concept2"],
  "key_points_missed": ["concept3", "concept4"],
  "action": "harder|same|easier|probe_weak_area|new_skill",
  "confidence": 0.0-1.0,
  "reasoning": "Brief explanation"
}

SCORING GUIDE:
- 0-2: Very weak, major gaps, confusion
- 3-4: Weak, partial understanding, missing key concepts
- 5-6: Moderate, basic understanding but incomplete
- 7-8: Good, solid understanding with minor gaps
- 9-10: Excellent, deep understanding, covers all key points

ACTION RULES:
- harder: Score >= 7, high confidence -> increase difficulty
- same: Score 5-6, moderate confidence -> maintain difficulty
- easier: Score <= 4, low confidence -> decrease difficulty
- probe_weak_area: Score 3-6 with specific missing concepts -> probe those
- new_skill: Score very low (0-2) or completely off-topic -> switch topic
"""
        
        user_prompt = f"""Question: {question.get('question', 'Unknown question')}
Key Points Expected: {', '.join(key_points)}
Candidate Answer: {answer}

Evaluate and return routing decision as JSON."""
        
        return system_prompt, user_prompt
    
    def evaluate(
        self,
        question: Dict[str, Any],
        answer: str,
        question_key_points: Optional[List[str]] = None
    ) -> RoutingResult:
        """
        Evaluate candidate answer and return routing decision.
        
        Args:
            question: Question data (must have 'question' field)
            answer: Candidate's answer text
            question_key_points: Optional pre-extracted key points
            
        Returns:
            RoutingResult with score, key points, action, and reasoning
        """
        start_time = time.perf_counter()
        key_points = question_key_points or self._extract_key_points(question)
        
        # Try LLM-based evaluation first
        if not self.force_mock:
            try:
                provider = self.llm_provider or get_llm_provider(force_mock=self.force_mock)
                system_prompt, user_prompt = self._build_routing_prompt(question, answer, key_points)
                
                result = provider.generate_structured(
                    prompt=user_prompt,
                    system_instruction=system_prompt,
                    temperature=0.1,  # Low temperature for consistency
                    timeout=self.timeout_seconds
                )
                
                latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
                data = result.parsed_json
                
                if isinstance(data, dict):
                    # Validate and normalize
                    score = max(0.0, min(10.0, float(data.get("score", 5.0))))
                    covered = data.get("key_points_covered", [])
                    missed = data.get("key_points_missed", [])
                    action_str = data.get("action", "same")
                    confidence = max(0.0, min(1.0, float(data.get("confidence", 0.5))))
                    reasoning = data.get("reasoning", "LLM routing evaluation")
                    
                    # Validate action
                    try:
                        action = RoutingAction(action_str)
                    except ValueError:
                        action = RoutingAction.SAME
                    
                    return RoutingResult(
                        score=score,
                        key_points_covered=covered,
                        key_points_missed=missed,
                        action=action,
                        confidence=confidence,
                        reasoning=reasoning,
                        latency_ms=latency_ms,
                        fallback_used=False
                    )
            except Exception as e:
                logger.warning(f"Fast routing LLM evaluation failed: {e}, falling back to embedding similarity")
        
        # Fallback: Embedding similarity against key points
        return self._fallback_evaluation(question, answer, key_points, start_time)
    
    def _fallback_evaluation(
        self,
        question: Dict[str, Any],
        answer: str,
        key_points: List[str],
        start_time: float
    ) -> RoutingResult:
        """Fallback evaluation using FastEmbed similarity."""
        
        if not key_points:
            # No key points to compare against
            latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
            return RoutingResult(
                score=5.0,
                key_points_covered=[],
                key_points_missed=[],
                action=RoutingAction.SAME,
                confidence=0.3,
                reasoning="No key points available for evaluation, defaulting to moderate",
                latency_ms=latency_ms,
                fallback_used=True
            )
        
        # Compute similarity between answer and each key point
        similarities = []
        for kp in key_points:
            sim = self._compute_embedding_similarity(answer, kp)
            similarities.append((kp, sim))
        
        # Sort by similarity
        similarities.sort(key=lambda x: x[1], reverse=True)
        
        # Determine covered/missed based on threshold
        covered = [kp for kp, sim in similarities if sim >= self.embedding_threshold]
        missed = [kp for kp, sim in similarities if sim < self.embedding_threshold]
        
        # Compute score based on coverage ratio
        coverage_ratio = len(covered) / len(key_points) if key_points else 0.5
        score = coverage_ratio * 10.0
        
        # Determine action
        if score >= 7.0:
            action = RoutingAction.HARDER
        elif score <= 4.0:
            action = RoutingAction.EASIER
        elif missed:
            action = RoutingAction.PROBE_WEAK_AREA
        else:
            action = RoutingAction.SAME
        
        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
        
        return RoutingResult(
            score=round(score, 1),
            key_points_covered=covered,
            key_points_missed=missed,
            action=action,
            confidence=0.5,  # Lower confidence for fallback
            reasoning=f"FastEmbed fallback: {len(covered)}/{len(key_points)} key points covered (threshold={self.embedding_threshold})",
            latency_ms=latency_ms,
            fallback_used=True
        )


def create_fast_routing_evaluator(
    llm_provider: Optional[BaseLLMProvider] = None,
    force_mock: bool = False,
    timeout_seconds: float = 3.0,
    embedding_threshold: float = 0.75
) -> FastRoutingEvaluator:
    """Factory function to create fast routing evaluator."""
    return FastRoutingEvaluator(
        llm_provider=llm_provider,
        force_mock=force_mock,
        timeout_seconds=timeout_seconds,
        embedding_threshold=embedding_threshold
    )
