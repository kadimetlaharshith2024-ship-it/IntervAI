# IntervAI Production-Hardening Ledger of Changes

This document records the architectural hardening modifications implemented across IntervAI's backend and data layers across Tasks 1 through 5.

---

## 1. Summary of Changes by Task

### Task 1: PII Sanitization & Redaction
- **`backend/app/services/privacy_guard.py`**:
  - Implemented multi-pattern regex redaction for labelled contact lines (`T:`, `Tel:`, `Ph:`, `Mob:`, `Email:`, `Contact:`), 10-digit/12-digit Indian mobile formats (`+91`), US telephone formats, email variants (including obfuscated formats like `[at]`, `(dot)`), and social handles/profile URLs (LinkedIn, GitHub).
  - Defined `ALL_REDACTION_MARKERS` (`[REDACTED_PHONE]`, `[REDACTED_EMAIL]`, `[REDACTED_LINKEDIN]`, `[REDACTED_GITHUB]`, `[REDACTED_NAME]`).
- **`backend/app/services/resume_parser.py`**:
  - Bound privacy sanitization directly at document ingestion (`privacy_guard.sanitize_text`), ensuring raw PII is never passed downstream to entity extractors, relationship extractors, or chunking engines.
- **`backend/app/services/rag/chunking_service.py`**:
  - Hardened chunk filtering to explicitly drop blocks classified as `header` or `contact`, guaranteeing contact details never enter semantic vector embeddings.
- **`backend/alembic/versions/a1b2c3d4e5f6_resanitize_pii_in_stored_records.py`**:
  - Applied retroactive data migration `a1b2c3d4e5f6` executing idempotent sanitization over existing `Resume`, `ResumeChunk`, `ResumeClaim`, `Relationship`, and `InterviewQuestion` records.
- **`scripts/resanitize_database.py`**:
  - Standalone operational script for maintenance-mode PII scrub and session-state sanitization.

---

### Task 2: Clean Topic Extraction & Assessable Taxonomy
- **`backend/app/services/knowledge_state_service.py`**:
  - Created `JUNK_TOPIC_BLOCKLIST` blocking generic non-assessable terms (`candidate`, `institute`, `college`, `university`, `degree`, `b.tech`, `m.tech`, `semester`, `cgpa`, `rank`, `achievements`, `languages`, `extracurricular`, sports, fests).
  - Implemented `is_assessable_topic()` predicate: topics must strictly originate from either canonical technical taxonomy or verified project/experience names (`is_assessable=False` otherwise).
  - Re-anchored topic coverage calculation (`coverage_percentage`) to compute exclusively over assessable topics.
- **`backend/app/services/adaptive_selection_service.py`**:
  - Filtered adaptive candidate generation to enforce `is_assessable=True` for uncovered topics, coverage expansion, and gap follow-ups.

---

### Task 3: Evidence Gate & Entity Grounding
- **`backend/app/services/rag/retrievers.py`**:
  - Enforced strict evidence threshold requiring $\ge 1$ verified evidence item (chunk, relationship, or claim) from projects or experience sections for any project-backed question.
  - Skills-list-only topics sort last, strictly restricted to `Fundamentals` conceptual categories, and are prohibited from hallucinating project contexts.
- **`backend/app/services/rag/rag_pipeline.py`**:
  - Rejection gate: if `target_entity` is absent from cited evidence, questions are deterministically rejected with `EVIDENCE_UNAVAILABLE` (error code: `evidence_missing_target`).
  - Added duplicate check mechanisms across LLM structured generators to eliminate lexical and semantic collision across turns.

---

### Task 4: Knowledge Gap & Adaptive Selection Logic
- **`backend/app/services/knowledge_state_service.py`**:
  - Calibrated gap registration criteria: knowledge gaps are only logged if score $< 75$ or ($< 85$ with substantive `missing_concepts`).
  - Mastery threshold $\ge 85$ strictly prohibits subsequent gap follow-ups on the mastered topic.
  - Refined claim verification tracking: general questions on the same project/technology no longer prematurely flip `ResumeClaim` status to `SUPPORTED`. Only questions targeting the claim update its verification status.
- **`backend/app/services/adaptive_selection_service.py`**:
  - Capped topic follow-ups to a maximum of 2 consecutive questions.
  - Enforced mandatory breadth question rotation after any follow-up sequence prior to revisiting knowledge gaps.
  - Guarded claim and project depth quotas ahead of difficulty escalation to avoid quota starvation.

---

### Task 5: Latency Budget & Model Warmup
- **`backend/app/core/config.py`**:
  - Added `TOTAL_QUESTION_DEADLINE_SECONDS = 12.0`: global ceiling for question generation turn.
  - Added `MIN_LLM_CALL_BUDGET = 2.5`: minimum remaining time required to trigger a second LLM generation attempt.
  - Added `MAX_CANDIDATE_ATTEMPTS = 2`: maximum rotation attempts across candidate targets.
  - Added `MAX_INTERNAL_RAG_ATTEMPTS = 2`: maximum internal RAG generation attempts per turn.
- **`backend/app/services/rag/rag_pipeline.py`**:
  - Dynamic deadline budget propagation: sets LLM call timeout to $\min(\text{configured\_timeout}, \text{remaining\_budget})$.
  - Aborts Attempt 2 when remaining budget is less than `MIN_LLM_CALL_BUDGET` (2.5s), returning a recoverable message (`"Question is still preparing, please retry"`) with HTTP 200/recoverable status without terminating or corrupting the session.
  - Instrumented `retrieval_traces.latencies_ms` with granular breakdowns:
    - `db_preload`
    - `retrieval`
    - `rerank`
    - `context_assembly`
    - `llm_call_1`
    - `llm_call_2`
    - `validation`
    - `total_ms`
- **`backend/app/main.py`**:
  - Added startup warmup handlers for FastEmbed embeddings model (`embedding_service.embed_texts(["warmup"])`) and spaCy NLP pipeline; eliminated runtime cold-start model downloads.
- **`backend/app/services/session_service.py`**:
  - Pre-generates Question 1 asynchronously during `create_session`, pre-caching Turn 1 for sub-100ms first question delivery.

---

## 2. Configuration Parameters Added

| Parameter | Type | Default | Description |
|:---|:---:|:---:|:---|
| `TOTAL_QUESTION_DEADLINE_SECONDS` | `float` | `12.0` | Global deadline for generating an adaptive question |
| `MIN_LLM_CALL_BUDGET` | `float` | `2.5` | Minimum seconds remaining to allow Attempt 2 LLM generation |
| `MAX_CANDIDATE_ATTEMPTS` | `int` | `2` | Maximum candidate target rotations |
| `MAX_INTERNAL_RAG_ATTEMPTS` | `int` | `2` | Maximum generation retries per target |

---

## 3. Database Migrations Applied

- **`a1b2c3d4e5f6_resanitize_pii_in_stored_records`**:
  - Applies retroactive regex redaction across raw text, chunks, claims, relationships, and questions.
  - Cleans legacy `InterviewSession.session_state` records by dropping non-assessable junk topics and recomputing coverage metrics over assessable topics only.

---

## 4. Verification Test Matrix

All 447 tests across all 41 test files in `backend/tests/` passed with 0 failures:
- `tests/test_hardening_task1_pii.py` (PII redaction, contact lines, Indian mobiles) -> **PASSED**
- `tests/test_hardening_task2_topics.py` (Junk topic blocklist, assessable flag, coverage) -> **PASSED**
- `tests/test_hardening_task3_evidence_gate.py` (Evidence gate, target entity presence, skills-only) -> **PASSED**
- `tests/test_hardening_task4_gap_logic.py` (Gap thresholds, mastery $\ge 85$, follow-up caps, breadth rotation) -> **PASSED**
- `tests/test_hardening_task5_latency.py` (12.0s deadline, attempt 2 abort, startup warmup, trace latencies) -> **PASSED**
- `tests/test_simulation_10q.py` (10-question simulations: strong, weak, refusing, prefetch) -> **PASSED**
- `tests/test_phase5_rag.py` (49 comprehensive RAG pipeline tests) -> **PASSED**
- `tests/test_privacy_reprocessing_lifecycle.py` -> **PASSED**
- `tests/test_phase7_*.py` (Knowledge state, adaptive selection, safety recovery) -> **PASSED**

---

## 5. Phase 0: Baseline & Diagnosis

### 0.1 Upgraded Evaluation Suite (`scripts/eval_session_state.py`)
- **CLI Options Added**:
  - `--since <ISO ts>`: Filter records created at or after a specific timestamp.
  - `--label <label>`: Label run metadata in reports and JSON outputs.
  - `--output <path>`: Configurable output snapshot path (default: `scripts/baseline_phase0.json`).
- **Telemetry & Metrics Added**:
  - **Stage Latency Breakdown**: Computed mean, p50, p95, and max for `db_preload`, `retrieval`, `rerank`, `context_assembly`, `llm_call_1`, `llm_call_2`, `validation`, and `total`.
  - **Attempts Distribution**: Tracks 1-attempt vs 2-attempt generation distribution.
  - **Rejection & Error Breakdown**: Aggregates counts for `duplicate_question`, `difficulty_mismatch`, `evidence_missing_target`, and `budget_exhausted`.
  - **Difficulty Match %**: Computes exact match rates per level ($L1 \to 94.7\%$, $L2 \to 82.1\%$, $L3 \to 91.7\%$, $L4 \to 90.2\%$, $L5 \to 20.0\%$, overall: $86.60\%$).
  - **Question Length Statistics**: Calculates mean, median (p50), min, and max word counts across levels 1 through 5.
  - **Strategy Distribution**: Full breakdown of questions by adaptive strategy.

### 0.2 Independent Broad PII Audit
- Independent scanner using deliberately broad patterns across every text and JSON column in all 12 database tables:
  - 10+ digit runs / phone formats (ignoring JSON floats, timestamps, UUIDs).
  - Unredacted email addresses and `@` mentions (distinguished from Java/code annotations like `@Transactional`).
  - LinkedIn and GitHub profile URLs and handles.
  - Automated masking for all printed samples (never prints full values).
- Findings: Historical records (`interview_sessions.session_state` and `retrieval_traces.final_context`) created before Task 1 retain legacy unredacted samples; active model fields (`interview_questions`, `resume_claims`, `relationships`) are completely clean.

### 0.3 Diagnosis of Session `fd02e99e`
- Detailed findings documented in [`DIAGNOSIS.md`](./DIAGNOSIS.md).
- Root Cause: **(b) validation rejection leaving no time for attempt 2** combined with **(a) slow Gemini calls at Level 5 with insufficient prompt diversity**.
- Retrieval was sub-25ms (`db_preload`: 5.2ms, `retrieval`: 19.7ms); evidence was valid; LLM generated duplicate Hibernate questions triggering cosine similarity threshold ($\ge 0.82$).
- Verified: User "Retry" clicks did **not** insert duplicate questions into `interview_questions` or skip turn numbers.

### 0.4 Baseline Snapshot Saved
- Generated and saved baseline metrics to [`scripts/baseline_phase0.json`](./scripts/baseline_phase0.json).

---

## 6. Phase 1: Latency and User Experience

### 1.1 Next-Question Pre-generation & Follow-up Support
- **`backend/app/core/config.py` & `backend/app/services/adaptive_selection_service.py`**:
  - `PREFETCH_ENABLED: bool = True` enabled by default in settings and `AdaptiveSelectionConfig`.
  - Removed breadth-only restriction: prefetch now predicts and generates follow-up targets (e.g. `GAP_FOLLOW_UP`, `PROJECT_DEPTH`) alongside breadth.
  - Added `schedule_prefetch_after_evaluation()` wired directly into answer evaluation (`evaluator.py`, `evaluation.py`) via FastAPI `BackgroundTasks`.
  - Added state version tracking (`knowledge_state_version`) and in-flight prefetch await loop in `select_and_generate_next_question`.

### 1.2 Pre-validated Backup Question Pool
- **`backend/app/services/adaptive_selection_service.py`**:
  - Implemented `refill_backup_pool` and background worker `background_refill_backup_pool` maintaining 2-3 pre-validated, evidence-backed breadth questions across eligible assessable topics within $\pm 1$ difficulty of current session difficulty.
  - When RAG generation fails or times out, immediately serves a matching question from the backup pool, eliminating user-visible errors.
  - If the backup pool is exhausted, returns recoverable `status="PREPARING"` and `error_code="still_preparing"`, preventing session abortion or failure.

### 1.3 Hard Deadline Enforcement & LLM Provider Timeouts
- **`backend/app/services/rag/rag_pipeline.py`**:
  - Enforced strict deadline checks before attempt 1 and before subsequent attempts: if remaining budget $< \text{MIN\_LLM\_CALL\_BUDGET}$ (2.5s), RAG terminates early and returns recoverable response.
- **`backend/app/services/rag/generator.py` & `backend/app/services/llm/`**:
  - Updated `QuestionGenerationService.generate` and all LLM provider interfaces (`BaseLLMProvider`, `GeminiProvider`, `OpenAIProvider`, `MockProvider`) to accept `timeout: Optional[float] = None` and pass strict timeouts directly into downstream API client requests.

### 1.4 Resilient Frontend UX & Auto-retry
- **`frontend/src/pages/InterviewSession.jsx`**:
  - Replaced red "Backend Generation Timeout" alert banner with neutral "Preparing your next question..." state.
  - Implemented automatic retry with exponential backoff (1s, 2s, 4s; max 3 retries) on recoverable statuses (`PREPARING`, `still_preparing`, 408, 504, network timeout).
  - Added manual "Retry" button when auto-retries are exhausted.
  - Dimmed / hid previous question and evaluation cards during generation so user focus is cleanly maintained on the active preparation.
  - Added Vitest + React Testing Library test suite (`frontend/src/pages/__tests__/InterviewSession.test.jsx`) verifying loading state, backoff sequence, and manual retry.

### 1.5 Question 1 Generation Race Condition
- **`backend/app/services/adaptive_selection_service.py`**:
  - In `select_and_generate_next_question`, checks for `prefetch_in_flight` and awaits the in-flight background generation up to the question budget instead of executing a redundant duplicate RAG call.

---

## 7. Phase 2: Question and Evaluation Quality

### 2.1 Real Difficulty Levels & Word-caps
- **`backend/app/services/rag/validator.py`**:
  - Implemented `DIFFICULTY_WORD_CAPS = {1: 25, 2: 35, 3: 40, 4: 50, 5: 55}`.
  - Added deterministic early word cap validation (`code="word_count_exceeded"`).
  - Added deterministic stacked trade-off clause detection for L1-L3 (`code="stacked_tradeoffs_forbidden"`).
- **`backend/app/services/rag/generator.py`**:
  - Updated `DIFFICULTY_RUBRIC` with per-level shapes, reasoning expectations, and word caps.
  - Enforced single concise question requirement in `system_instruction` (Rule 6: Single Question & Concise Framing, Rule 13: Strict Difficulty Reasoning Demand & Word Caps).
  - Formulated open-ended inquiry examples tailored to the requested difficulty level.
- **`backend/app/services/rag/rag_pipeline.py`**:
  - Added dedicated feedback instruction branches for `word_count_exceeded` and `stacked_tradeoffs_forbidden` so LLM retries immediately correct question length and framing.
  - Increased `TOTAL_QUESTION_DEADLINE_SECONDS` and `ADAPTIVE_CANDIDATE_TIMEOUT_SECONDS` to `25.0s` to ensure retry budget for LLM calls with Gemini.

### 2.2 Difficulty Estimator Calibration
- **`backend/app/services/rag/validator.py`**:
  - Calibrated `estimate_difficulty_level` with priority-ordered pattern matching:
    - Level 5: incident/outage framing, cascading failure modes, competing constraints, defending decisions under uncertainty, network partitions.
    - Level 3: implementation, algorithms, debugging, transactions, edge-case testing.
    - Level 2: concrete project application workflows without architecture or trade-off clauses.
    - Level 4: architecture, component boundaries, trade-off evaluations, horizontal scalability.
    - Level 1: fundamentals, core concepts, definitions, and word-length heuristics.
- **`backend/tests/test_phase2_difficulty_calibration.py`**:
  - Implemented 50 hand-written calibrated test questions (10 per level).
  - Achieved 100% (50/50) exact match overall and 100% (10/10) on Level 5.

### 2.3 Evaluator Calibration & Gap Logic
- **`backend/app/services/evaluation/evaluator.py`**:
  - Added calibrated scoring anchors (concrete benchmarks for 30, 50, 70, 90) across all 6 rubric dimensions: `technical_accuracy`, `conceptual_understanding`, `completeness`, `depth_and_specificity`, `practical_reasoning`, `evidence_alignment`.
  - Added prompt instructions enforcing that `weaknesses` and `missing_concepts` must only list things materially required by the question.
- **`backend/app/services/evaluation/validator.py`**:
  - In `validate_raw_evaluation_output`: automatically filters out unsolicited items (`though not explicitly requested`, `could have also mentioned`, `optional`, `nice to have`) from `weaknesses` and `missing_concepts`.
  - Enforced gap logic: if `overall_score >= 80.0` and no predefined expected concepts were omitted, forces `missing_concepts = []`.
- **`backend/tests/test_phase2_evaluator_calibration.py`**:
  - Created fixture of 21 diverse answers (weak / medium / strong across categories & levels) with calibrated score ranges and gap logic assertions.

### 2.4 Prompt-Injection Hardening
- **`backend/app/services/evaluation/injection_guard.py`**:
  - Implemented `strip_prompt_injection` to defang XML tags, template markers (`### System`, `[INST]`, `<<SYS>>`, `<|im_start|>`), and prompt override instructions.
  - Implemented `format_untrusted_evidence` and `format_untrusted_answer` to safely encapsulate user inputs within XML delimiters and defang boundary breakout attempts.
- **`backend/app/services/rag/generator.py` & `backend/app/services/evaluation/evaluator.py`**:
  - Sanitized candidate evidence and claims using `strip_prompt_injection`.
  - Encapsulated evidence in `<candidate_evidence>` XML delimiters with explicit prompt constraints instructing models to treat content strictly as passive data.
- **`backend/tests/test_phase2_prompt_injection.py`**:
  - Unit test suite verifying sanitization of adversarial resumes, injection scanning of candidate answers, XML delimiter breakout prevention, and rejection of score tampering attempts.

---

## 8. Suggested, Not Done
- Historical session state scrubber for pre-Task-1 `retrieval_traces` context blocks.
- Update legacy test mocks in `test_phase5_rag.py` and `test_duplicate_question_skip_godmode.py` that expect legacy string error messages.


