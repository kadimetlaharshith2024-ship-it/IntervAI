import time
import re
import json
from typing import Dict, Any, Optional, List
from app.services.llm.base import BaseLLMProvider, LLMGenerationResult

class SDKContractFakeProvider(BaseLLMProvider):
    """
    Fake LLM provider enforcing Google GenAI SDK's strict contract rules:
    - Minimum manually set deadline/timeout allowed is 10.0 seconds.
    - If timeout < 10.0s, raises exact 400 INVALID_ARGUMENT as real SDK.
    - Can simulate controllable execution latency and multi-candidate output.
    """
    def __init__(
        self,
        model_name: str = "gemini-3.1-flash-lite",
        simulated_latency_s: float = 0.05,
        default_difficulty: int = 3,
        auto_generate_candidates: bool = True
    ):
        self.model_name = model_name
        self.simulated_latency_s = simulated_latency_s
        self.default_difficulty = default_difficulty
        self.auto_generate_candidates = auto_generate_candidates
        self.call_count = 0
        self.timeouts_received: List[Optional[float]] = []
        self.prompts_received: List[str] = []

    def generate_structured(
        self,
        prompt: str,
        system_instruction: str,
        temperature: float = 0.2,
        timeout: Optional[float] = None
    ) -> LLMGenerationResult:
        self.call_count += 1
        self.timeouts_received.append(timeout)
        self.prompts_received.append(prompt)

        # 1. Enforce Google GenAI SDK Contract: Minimum timeout is 10 seconds
        if timeout is not None and timeout < 10.0:
            int_t = int(timeout)
            raise ValueError(
                f"Provider execution failure: 400 INVALID_ARGUMENT. "
                f"{{'error': {{'code': 400, 'message': 'Manually set deadline {int_t}s is too short. Minimum allowed deadline is 10s.', 'status': 'INVALID_ARGUMENT'}}}}"
            )

        if self.simulated_latency_s > 0:
            time.sleep(self.simulated_latency_s)

        # Extract target category, difficulty, entity, and project from prompt if present
        cat_match = re.search(r"Target Category:\s*([^\n\r]+)", prompt)
        req_category = cat_match.group(1).strip() if cat_match else "Architecture"

        diff_match = re.search(r"Target Difficulty:\s*Level\s*(\d+)", prompt)
        req_diff = int(diff_match.group(1).strip()) if diff_match else self.default_difficulty

        entity_match = re.search(r"Target Entity Focus:\s*([^\n\r]+)", prompt)
        target_entity: Optional[str] = entity_match.group(1).strip() if entity_match else None

        project_match = re.search(r"(?:Target Project Focus|Project):\s*([^\n\r]+)", prompt)
        target_project: Optional[str] = project_match.group(1).strip() if project_match else None

        entity_phrase = target_entity or "the core mechanism"
        project_phrase = target_project or "this system"

        # Extract evidence ID if present
        ev_match = re.search(r"\[([a-zA-Z0-9_\-]+)\]", prompt)
        ev_id = ev_match.group(1) if ev_match else "chk_default_evidence_1"

        if req_diff == 1:
            q1 = f"What is the standard definition of {entity_phrase} used in {project_phrase}?"
            q2 = f"Can you define the elementary concept behind {entity_phrase} in {project_phrase}?"
            q3 = f"Name the elementary components of {entity_phrase} inside {project_phrase}?"
        elif req_diff == 2:
            q1 = f"How does your {project_phrase} project use {entity_phrase} during normal execution?"
            q2 = f"Explain how to integrate {entity_phrase} smoothly within your {project_phrase} project?"
            q3 = f"In your {project_phrase} project, how does {entity_phrase} handle incoming data?"
        elif req_diff == 3:
            q1 = f"How would you implement and debug connection leak handling and transaction boundaries in {entity_phrase} for {project_phrase}?"
            q2 = f"How would you write idempotent retry handling and unhandled async exceptions in {entity_phrase} for {project_phrase}?"
            q3 = f"How would you handle boundary edge cases and safe cache invalidation in {entity_phrase} for {project_phrase}?"
        elif req_diff == 5:
            q1 = f"During a cascading failure and network partition under extreme database skew, how would you defend your failover strategy in {entity_phrase} for {project_phrase}?"
            q2 = f"Under competing latency constraints during an active incident, how would you defend your fallback decision in {entity_phrase} for {project_phrase}?"
            q3 = f"When facing a split-brain condition and blast radius propagation, how would you defend your automated recovery choice in {entity_phrase} for {project_phrase}?"
        else:
            q1 = f"How would you design the component boundaries and architectural trade-offs in {entity_phrase} for {project_phrase}?"
            q2 = f"What architectural trade-offs govern the service decoupling and horizontal auto-scaling in {entity_phrase} for {project_phrase}?"
            q3 = f"How would you structure the boundary between event-driven ingestion and storage in {entity_phrase} for {project_phrase}?"

        # Check if 3 candidates were requested (Phase 1.6 requirement 3)
        if "candidates" in prompt.lower() or "3 distinct candidate" in system_instruction.lower():
            parsed_json = {
                "candidates": [
                    {
                        "question": q1,
                        "category": req_category,
                        "difficulty": req_diff,
                        "target_project": target_project,
                        "target_entity": target_entity,
                        "evidence_ids": [ev_id],
                        "rationale": f"Candidate 1 evaluating {entity_phrase} mechanisms."
                    },
                    {
                        "question": q2,
                        "category": req_category,
                        "difficulty": req_diff,
                        "target_project": target_project,
                        "target_entity": target_entity,
                        "evidence_ids": [ev_id],
                        "rationale": f"Candidate 2 evaluating {entity_phrase} mechanisms."
                    },
                    {
                        "question": q3,
                        "category": req_category,
                        "difficulty": req_diff,
                        "target_project": target_project,
                        "target_entity": target_entity,
                        "evidence_ids": [ev_id],
                        "rationale": f"Candidate 3 evaluating {entity_phrase} mechanisms."
                    }
                ]
            }
        else:
            parsed_json = {
                "question": f"How would you approach designing the architecture and operational trade-offs of {entity_phrase} within {project_phrase}?",
                "category": "Architecture",
                "difficulty": self.default_difficulty,
                "target_project": target_project,
                "target_entity": target_entity,
                "target_claim_id": None,
                "target_relationship_id": None,
                "evidence_ids": [ev_id],
                "rationale": f"Evaluates architectural design and trade-offs of {entity_phrase}."
            }

        return LLMGenerationResult(
            raw_content=json.dumps(parsed_json),
            parsed_json=parsed_json,
            provider="fake_contract",
            model=self.model_name,
            latency_ms=round(self.simulated_latency_s * 1000, 2),
            usage={"prompt_tokens": 450, "candidates_tokens": 180}
        )
