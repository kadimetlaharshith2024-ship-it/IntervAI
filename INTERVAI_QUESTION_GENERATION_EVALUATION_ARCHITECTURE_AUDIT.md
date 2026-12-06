# INTERVAI — Question Generation & Answer Evaluation Architecture Audit

**Date:** 2026-12-06  
**Auditor:** AI Assistant  
**Scope:** Complete codebase audit of question generation and answer evaluation pipelines

---

## Executive Summary

The IntervAI codebase implements a sophisticated adaptive technical interview platform with:
- **Centralized Question Bank** for Technical Skills (Q1-Q3) with 235 questions across 7 skills
- **Resume-grounded Project Questions** (Q4-Q6) generated via RAG + LLM
- **6-question fixed structure** (3 skills + 3 projects) with strict phase separation
- **Interview-level difficulty progression** (not intra-interview)
- **Comprehensive evaluation** with 6-dimensional rubric and contradiction detection
- **Background job architecture** for progressive project question generation

**Critical Finding:** The function `background_refill_backup_pool` is imported and called in multiple places but **is not defined anywhere** in the codebase - this will cause runtime errors.

---

## Phase 1 — Question Generation File Mapping

### 1.1 Core Question Generation Files

| File | Responsibility | Status |
|------|----------------|--------|
| `backend/app/services/rag/rag_pipeline.py` | Main orchestration: retrieval → candidate generation → validation → persistence | Active - Core pipeline |
| `backend/app/services/rag/generator.py` | LLM prompt construction, candidate parsing, evidence citation validation | Active - Core generation |
| `backend/app/services/rag/validator.py` | Pre-LLM validation (word count, phase correctness, project grounding) | Active - Validation |
| `backend/app/services/rag/retrievers.py` | BM25, vector, hybrid retrieval with caching | Active - Retrieval |
| `backend/app/services/rag/reranker.py` | Cross-encoder reranking | Active - Reranking |
| `backend/app/services/rag/chunking_service.py` | Resume section chunking (skills + projects only) | Active - Chunking |
| `backend/app/services/rag/claim_service.py` | Claim extraction from relationships | Active - Claims |

### 1.2 Question Bank Files

| File | Responsibility | Status |
|------|----------------|--------|
| `backend/app/models/question_bank.py` | SQLAlchemy models: QuestionBankQuestion, QuestionBankImportLog, CandidateQuestionHistory | Active - Models |
| `backend/app/services/question_bank_service.py` | CRUD, import, coverage validation, selection engine | Active - Service |
| `backend/app/api/v1/endpoints/question_bank.py` | REST endpoints for question bank management | Active - API |
| `backend/app/resources/question_bank_seed.json` | 235 seed questions across 7 skills | Active - Seed data |

### 1.3 Question Selection & Session Management

| File | Responsibility | Status |
|------|----------------|--------|
| `backend/app/services/adaptive_selection_service.py` | Main adaptive engine: selection strategies, phase logic, background prefetch | Active - Core adaptive engine (2675 lines) |
| `backend/app/services/session_service.py` | Session CRUD, question plan generation, state sync | Active - Session management |
| `backend/app/services/generation_job_manager.py` | Single-flight background job manager (Phase 1.6) | Active - Job manager |
| `backend/app/api/v1/endpoints/sessions.py` | Session API endpoints including `/next-question` | Active - API |

### 1.4 Supporting Files

| File | Responsibility | Status |
|------|----------------|--------|
| `backend/app/services/llm/factory.py` | LLM provider factory (Gemini, OpenAI, Mock) | Active |
| `backend/app/services/llm/gemini.py` | Gemini provider implementation | Active |
| `backend/app/services/llm/openai.py` | OpenAI provider implementation | Active |
| `backend/app/services/llm/mock.py` | Mock provider for testing | Active - Test |
| `backend/app/services/llm/fake.py` | Fake provider with prompt analysis | Active - Test |
| `backend/app/services/resume_service.py` | Resume parsing, section detection, entity extraction | Active |
| `backend/app/services/entity_service.py` | Skill entity extraction from resume | Active |
| `backend/app/services/relationship_service.py` | Relationship extraction (projects only) | Active |
| `backend/app/services/knowledge_state_service.py` | Candidate Knowledge State engine (Phase 7.2) | Active |
| `backend/app/core/canonicalizer.py` | Skill canonicalization, alias mapping | Active |
| `backend/app/services/evaluation/injection_guard.py` | Prompt injection detection & stripping | Active |

### 1.5 Frontend Question Generation Components

| File | Responsibility | Status |
|------|----------------|--------|
| `frontend/src/pages/InterviewSession.jsx` | Main interview UI: question display, answer input, next-question flow | Active |
| `frontend/src/pages/InterviewEntry.jsx` | Interview start page (resume selection, 6-question preview) | Active |
| `frontend/src/api/interview.js` | API client for interview operations | Active |

---

## Phase 2 — Answer Evaluation File Mapping

### 2.1 Core Evaluation Files

| File | Responsibility | Status |
|------|----------------|--------|
| `backend/app/services/evaluation/evaluator.py` | Main evaluation service: prompt building, LLM call, validation, persistence | Active - Core evaluator (718 lines) |
| `backend/app/services/evaluation/contradiction_analyzer.py` | Deterministic contradiction detection against resume evidence | Active |
| `backend/app/services/evaluation/injection_guard.py` | Prompt injection detection & stripping | Active |
| `backend/app/services/evaluation/scorecard.py` | Session scorecard aggregation | Active |
| `backend/app/services/evaluation/rubric.py` | Rubric definitions, category weights | Active |

### 2.2 Evaluation API & Models

| File | Responsibility | Status |
|------|----------------|--------|
| `backend/app/api/v1/endpoints/evaluation.py` | `/submit`, `/question/{id}/history`, `/session/{id}/scorecard` | Active - API |
| `backend/app/models/interview.py` | InterviewSession, InterviewQuestion, InterviewAnswer models | Active - Models |
| `backend/app/schemas/evaluation.py` | Pydantic schemas for evaluation I/O | Active - Schemas |

### 2.3 Frontend Evaluation Components

| File | Responsibility | Status |
|------|----------------|--------|
| `frontend/src/pages/InterviewSession.jsx` | Answer input, evaluation display, score/feedback rendering | Active |
| `frontend/src/api/interview.js` | `submitAnswer()`, `getSessionScorecard()`, `getInterviewState()` | Active |

---

## Phase 3 — Complete Execution Flows

### 3.1 Question Generation Flow

```
Resume Upload (POST /api/v1/resumes)
    │
    ▼
Resume Parsing & Section Detection (resume_service.py:extract_pdf_content, segment_resume_sections)
    │
    ▼
Privacy Sanitization (privacy_guard.py:sanitize_text)
    │
    ▼
Section Detection (resume_service.py:detect_sections)
    │
    ▼
Skill Entity Extraction (entity_service.py:extract_entities_from_text)
    │
    ▼
Relationship Extraction - Projects Only (relationship_service.py:extract_and_store_relationships_advanced)
    │
    ▼
Project Record Creation (relationship_service.py:extract_and_store_projects → Project model)
    │
    ▼
RAG Chunking (chunking_service.py:chunk_resume → skills + projects sections only)
    │
    ▼
Embedding & Vector Indexing (rag_pipeline.py + retrievers.py)
    │
    ▼
Session Creation (POST /sessions/start → session_service.py:create_session)
    │
    ▼
Question Plan Generation (session_service.py:_generate_question_plan)
    ├── Q1-Q3: Skills questions from Question Bank (question_bank_service.py:select_questions_for_candidate)
    └── Q4-Q6: Project questions (planned, generated on-demand)
    │
    ▼
Next Question Request (POST /sessions/{id}/next-question)
    │
    ▼
Rate Limiting (rate_limiter.py)
    │
    ▼
Session State Check (IN_PROGRESS, budget check)
    │
    ▼
Adaptive Selection (adaptive_selection_service.py:determine_next_question_target)
    │
    ├── Skills Phase (Q1-Q3): Select from Question Bank
    │   └── question_bank_service.py:select_questions_for_candidate
    │       ├── Normalize candidate skills
    │       ├── Filter by difficulty
    │       ├── Exclude seen questions (CandidateQuestionHistory)
    │       ├── Ensure topic diversity
    │       └── Return 3 questions
    │
    └── Projects Phase (Q4-Q6): Adaptive RAG generation
        ├── adaptive_selection_service.py:determine_next_question_target
        │   ├── Phase filtering (skills vs projects)
        │   ├── Strategy selection (uncovered topic, claim verification, relationship, project depth)
        │   └── Target project/entity/category/difficulty
        │
        ├── RAG Retrieval (rag_pipeline.py:generate_grounded_question)
        │   ├── BM25 Retrieval (retrievers.py:BM25LexicalRetriever.retrieve)
        │   ├── Vector Retrieval (retrievers.py:VectorRetriever.retrieve)
        │   ├── Hybrid Merge + Rerank (reranker.py:reranker.rerank)
        │   └── Evidence citation extraction
        │
        ├── LLM Generation (generator.py:generate_candidates)
        │   ├── Prompt construction with evidence, category, difficulty, target
        │   ├── LLM call via factory (factory.py:get_llm_provider)
        │   ├── Structured JSON output validation
        │   └── Evidence citation verification
        │
        ├── Validation (validator.py:validate_question)
        │   ├── Phase correctness (skills phase: no project refs; projects phase: must have project)
        │   ├── Word count per difficulty
        │   ├── Evidence grounding (all cited IDs must exist)
        │   ├── Duplicate check (current session + recent sessions)
        │   └── Project grounding (no unstated tech)
        │
        ├── Persistence (InterviewQuestion model)
        │   ├── Save to DB with evidence_ids, category, difficulty, target_project
        │   └── Associate with session
        │
        └── Background Progressive Generation
            ├── After Q1 → trigger Q4 generation (background_generate_project_question)
            ├── After Q2 → trigger Q5 generation
            └── After Q3 → trigger Q6 generation
            (generation_job_manager.py: single-flight job manager)

    ▼
API Response (AdaptiveNextQuestionResponse)
    ├── If ready: GENERATED with question data
    ├── If preparing: PREPARING with job_id
    └── Client polls /generation-job/{job_id} if PREPARING
    │
    ▼
Frontend Display (InterviewSession.jsx)
```

### 3.2 Answer Evaluation Flow

```
Candidate Answer Submission (POST /evaluation/submit)
    │
    ▼
Rate Limiting (RATE_LIMIT_EVALUATION_PER_MIN)
    │
    ▼
Request Validation (evaluation.py:submit_and_evaluate_answer)
    ├── Verify session access
    ├── Load question (InterviewQuestion)
    ├── Verify resume access
    │
    ▼
Answer Persistence (InterviewAnswer model)
    ├── status = PENDING
    ├── attempt_number = 1
    │
    ▼
Answer Evaluator (answer_evaluator.evaluate_answer)
    │
    ▼
Prompt Injection Check (injection_guard.py:scan_for_prompt_injection)
    ├── If detected → fast-path refusal (score=0, status=FAILED)
    │
    ▼
Contradiction Analysis (contradiction_analyzer.py:analyze)
    ├── Extract candidate assertions from answer
    ├── Match against resume evidence (chunks, relationships, claims)
    ├── Detect: CONTRADICTION / SUPPORTED / UNVERIFIED_ADDITION / HYPOTHETICAL / NO_APPLICABLE_EVIDENCE
    │
    ▼
Prompt Construction (evaluator.py:_build_evaluation_prompt)
    ├── Question context (text, category, difficulty)
    ├── Expected concepts (from question.expected_concepts)
    ├── Resume evidence (question.evidence_text)
    ├── Targeted claim (question.targeted_claim)
    ├── Contradiction findings (if any)
    ├── Rubric dimensions + category weights
    ├── XML-wrapped untrusted candidate answer
    │
    ▼
LLM Evaluation Call (factory.py:get_llm_provider → generate_structured)
    ├── Provider: Gemini / OpenAI / Mock
    ├── Temperature: 0.2
    ├── JSON schema output
    │
    ▼
Structured Output Validation (Pydantic: EvaluationOutputSchema)
    ├── 6 dimension scores (0-100)
    ├── Feedback (summary, strengths, weaknesses, missing_concepts, key_takeaways)
    ├── Missing concepts must be empty if score >= 80
    │
    ▼
Contradiction Score Capping
    ├── If CONTRADICTION detected → evidence_alignment capped at 35
    │
    ▼
Fast-Path Handling
    ├── Refusal/Empty → score=0, status=FAILED
    ├── Short answer → fast evaluation
    │
    ▼
Score Calculation
    ├── Weighted sum by category weights (CATEGORY_WEIGHTS)
    ├── Overall score = weighted sum
    │
    ▼
Persistence (InterviewAnswer model)
    ├── scores, feedback, metadata, latency, provider/model
    ├── status = EVALUATED
    │
    ▼
Knowledge State Update (knowledge_state_service.py:update_from_evaluation)
    ├── Topic mastery (difficulty-aware, recency-weighted)
    ├── Project understanding
    ├── Relationship understanding
    ├── Claim verification
    ├── Gap resolution/creation (Task 4 hardened logic)
    ├── Strong/weak summary
    │
    ▼
Scorecard Update (scorecard_aggregator.py:calculate_session_scorecard)
    ├── Category breakdowns
    ├── Overall score
    │
    ▼
API Response (EvaluationResponseSchema)
    ├── Scores, feedback, metadata, session progress
    │
    ▼
Frontend Display (InterviewSession.jsx)
    ├── Score badges, feedback sections, progress
```

---

## Phase 4 — File-by-File Architecture Report

### 4.1 Question Generation Files

| Field | Details |
|-------|---------|
| **File Path** | `backend/app/services/rag/rag_pipeline.py` |
| **Responsibility** | Main orchestration layer for grounded question generation. Coordinates retrieval, candidate generation, validation, and persistence. |
| **Main Classes** | `RAGPipelineService` (singleton `rag_pipeline`) |
| **Main Functions** | `generate_grounded_question()` - main entry point; `_build_retrieval_context()`; `_validate_candidates()` |
| **Called By** | `adaptive_selection_service.py:select_and_generate_next_question()`; `sessions.py:/next-question` endpoint |
| **Calls Into** | `retrievers.py` (BM25, Vector, Hybrid); `generator.py` (QuestionGenerationService); `validator.py` (GroundingValidator); `adaptive_selection_service` (selection); `generation_job_manager` (background jobs) |
| **Database Interaction** | Reads: ResumeChunk, ResumeClaim, Relationship; Writes: InterviewQuestion |
| **LLM Interaction** | Indirect via `generator.py` → LLM factory |
| **Status** | Active - Core pipeline |
| **Importance** | Critical |

| Field | Details |
|-------|---------|
| **File Path** | `backend/app/services/rag/generator.py` |
| **Responsibility** | LLM prompt construction, candidate generation, evidence citation validation, JSON parsing |
| **Main Classes** | `QuestionGenerationService` (singleton `question_generator`), `QuestionOutputSchema` |
| **Main Functions** | `generate_candidates()` - batch generation; `generate()` - single question; `_parse_single_candidate()` - citation validation |
| **Called By** | `rag_pipeline.py:generate_grounded_question()` |
| **Calls Into** | LLM factory (`factory.py:get_llm_provider`); `injection_guard.py:strip_prompt_injection`; `canonicalizer.py` |
| **Database Interaction** | None directly (receives context from RAG pipeline) |
| **LLM Interaction** | Direct - calls provider.generate_structured() |
| **Status** | Active - Core generation |
| **Importance** | Critical |

| Field | Details |
|-------|---------|
| **File Path** | `backend/app/services/rag/validator.py` |
| **Responsibility** | Pre-LLM validation: word count, phase correctness, project grounding, duplicate check, evidence citation verification |
| **Main Classes** | `GroundingValidator` |
| **Main Functions** | `validate()` - main validation; `estimate_difficulty_level()` - deterministic difficulty estimation |
| **Called By** | `rag_pipeline.py:_validate_candidates()` |
| **Calls Into** | `canonicalizer.py` (canonicalization) |
| **Database Interaction** | None |
| **LLM Interaction** | None (deterministic validation) |
| **Status** | Active - Validation |
| **Importance** | Critical |

| Field | Details |
|-------|---------|
| **File Path** | `backend/app/services/rag/retrievers.py` |
| **Responsibility** | BM25 lexical retrieval, vector similarity retrieval, hybrid merge with caching |
| **Main Classes** | `BM25LexicalRetriever`, `VectorRetriever`, `HybridRetriever` |
| **Main Functions** | `retrieve()` - main retrieval; `get_or_build_resume_cache()` - caching |
| **Called By** | `rag_pipeline.py:_build_retrieval_context()` |
| **Calls Into** | `embedding_service.py` (vector embeddings); `chunking_service.py` (chunks) |
| **Database Interaction** | Reads: ResumeChunk; Writes: RetrievalTrace |
| **LLM Interaction** | None (embedding generation via provider) |
| **Status** | Active - Retrieval |
| **Importance** | Critical |

| Field | Details |
|-------|---------|
| **File Path** | `backend/app/services/adaptive_selection_service.py` |
| **Responsibility** | Main adaptive engine: selection strategies, phase logic (skills vs projects), difficulty calibration, background prefetch, backup pool, progressive project generation |
| **Main Classes** | `AdaptiveSelectionConfig`, `AdaptiveSelectionEngine` (singleton `adaptive_selection_engine`), `NextQuestionSelectionResult` |
| **Main Functions** | `determine_next_question_target()` - main selection; `select_and_generate_next_question()` - full pipeline; `background_generate_project_question()` - progressive generation; `_get_uncovered_topic_result()`, `_get_claim_result()`, `_get_relationship_result()`, `_get_project_depth_result()` |
| **Called By** | `sessions.py:/next-question` endpoint; `evaluator.py` (background triggers) |
| **Calls Into** | `rag_pipeline.py`; `knowledge_state_service`; `generation_job_manager`; `question_bank_service` |
| **Database Interaction** | Reads: InterviewSession, InterviewQuestion, InterviewAnswer, Relationship, ResumeClaim, ResumeChunk, Skill, ResumeSkill |
| **LLM Interaction** | Indirect via rag_pipeline |
| **Status** | Active - Core adaptive engine (2675 lines) |
| **Importance** | Critical |

| Field | Details |
|-------|---------|
| **File Path** | `backend/app/services/session_service.py` |
| **Responsibility** | Session CRUD, question plan generation, state sync, scorecard calculation |
| **Main Classes** | `InterviewSessionService` (singleton `session_service`) |
| **Main Functions** | `create_session()`, `start_interview()`, `select_and_generate_next_question()`, `get_interview_state()`, `sync_session_state()`, `_generate_question_plan()` |
| **Called By** | `sessions.py` endpoints |
| **Calls Into** | `adaptive_selection_service`, `knowledge_state_service`, `question_bank_service`, `scorecard_aggregator` |
| **Database Interaction** | Reads/Writes: InterviewSession, InterviewQuestion, InterviewAnswer |
| **LLM Interaction** | Indirect |
| **Status** | Active - Session management |
| **Importance** | Critical |

| Field | Details |
|-------|---------|
| **File Path** | `backend/app/services/generation_job_manager.py` |
| **Responsibility** | Single-flight background job manager (Phase 1.6). Exactly one generation job per (session_id, state_version). |
| **Main Classes** | `GenerationJobStatus`, `GenerationJob`, `GenerationJobManager` (singleton `generation_job_manager`) |
| **Main Functions** | `get_or_create_job()`, `wait_for_job()`, `get_job_status()`, `is_live_job_running()` |
| **Called By** | `sessions.py:/next-question` endpoint |
| **Calls Into** | `session_service.select_and_generate_next_question()` (via worker_fn) |
| **Database Interaction** | None (in-memory job tracking) |
| **LLM Interaction** | None directly |
| **Status** | Active - Job manager |
| **Importance** | Critical |

### 4.2 Question Bank Files

| Field | Details |
|-------|---------|
| **File Path** | `backend/app/models/question_bank.py` |
| **Responsibility** | Database models for centralized question bank |
| **Main Classes** | `QuestionBankQuestion`, `QuestionBankImportLog`, `CandidateQuestionHistory` |
| **Status** | Active |
| **Importance** | Critical |

| Field | Details |
|-------|---------|
| **File Path** | `backend/app/services/question_bank_service.py` |
| **Responsibility** | Question bank CRUD, import/export, coverage validation, intelligent selection engine |
| **Main Classes** | `QuestionBankService` (singleton `question_bank_service`) |
| **Main Functions** | `select_questions_for_candidate()`, `bulk_import_from_json()`, `get_coverage_report()`, `normalize_skill()` |
| **Called By** | `adaptive_selection_service.py` (skills phase); `session_service.py` (plan generation) |
| **Calls Into** | Models; `canonicalizer.py` (skill normalization) |
| **Database Interaction** | Reads/Writes: QuestionBankQuestion, CandidateQuestionHistory |
| **Status** | Active |
| **Importance** | Critical |

### 4.3 Answer Evaluation Files

| Field | Details |
|-------|---------|
| **File Path** | `backend/app/services/evaluation/evaluator.py` |
| **Responsibility** | Main evaluation engine: prompt building, LLM call, validation, persistence, knowledge state update |
| **Main Classes** | `AnswerEvaluatorService` (singleton `answer_evaluator`) |
| **Main Functions** | `evaluate_answer()` - main entry; `_build_evaluation_prompt()`; `_parse_evaluation_output()` |
| **Called By** | `evaluation.py:/submit` endpoint |
| **Calls Into** | `contradiction_analyzer.py`; `injection_guard.py`; LLM factory; `knowledge_state_service`; `scorecard_aggregator` |
| **Database Interaction** | Reads/Writes: InterviewAnswer, InterviewQuestion, InterviewSession |
| **LLM Interaction** | Direct - calls provider.generate_structured() |
| **Status** | Active - Core evaluator (718 lines) |
| **Importance** | Critical |

| Field | Details |
|-------|---------|
| **File Path** | `backend/app/services/evaluation/contradiction_analyzer.py` |
| **Responsibility** | Deterministic contradiction detection against resume evidence (chunks, relationships, claims) |
| **Main Classes** | `ContradictionAnalyzer` (singleton `contradiction_analyzer`) |
| **Main Functions** | `analyze()` - main entry; `_extract_candidate_assertions()`; `_match_against_evidence()`; `_classify_contradiction()` |
| **Called By** | `evaluator.py:evaluate_answer()` |
| **Calls Into** | `chunking_service`; `canonicalizer.py`; `ResumeChunk`, `Relationship`, `ResumeClaim` models |
| **Database Interaction** | Reads: ResumeChunk, Relationship, ResumeClaim |
| **LLM Interaction** | None (deterministic) |
| **Status** | Active |
| **Importance** | Critical |

| Field | Details |
|-------|---------|
| **File Path** | `backend/app/services/evaluation/injection_guard.py` |
| **Responsibility** | Prompt injection detection & stripping for candidate answers |
| **Main Functions** | `scan_for_prompt_injection()`, `strip_prompt_injection()`, `format_untrusted_answer()` |
| **Called By** | `evaluator.py:evaluate_answer()`, `generator.py` |
| **Status** | Active |
| **Importance** | Critical |

### 4.4 Session & Knowledge State Files

| Field | Details |
|-------|---------|
| **File Path** | `backend/app/services/knowledge_state_service.py` |
| **Responsibility** | Candidate Knowledge State engine (Phase 7.2): topic mastery, project understanding, relationship reasoning, claim verification, gap tracking |
| **Main Classes** | `CandidateKnowledgeStateEngine` (singleton `knowledge_state_service`) |
| **Main Functions** | `initialize_knowledge_state()`, `update_from_evaluation()`, `reconcile_knowledge_state()`, `get_or_initialize_knowledge_state()` |
| **Called By** | `evaluator.py:evaluate_answer()`, `session_service.py`, `adaptive_selection_service.py` |
| **Calls Into** | `canonicalizer.py`; `calculate_difficulty_aware_mastery()`; models |
| **Database Interaction** | Reads: ResumeSkill, Skill, Relationship, ResumeClaim; Writes: session_state JSON |
| **Status** | Active - 1100+ lines |
| **Importance** | Critical |

| Field | Details |
|-------|---------|
| **File Path** | `backend/app/services/evaluation/scorecard.py` |
| **Responsibility** | Session scorecard aggregation: category breakdowns, overall score, completion logic, interview-level difficulty progression |
| **Main Classes** | `ScorecardAggregator` (singleton `scorecard_aggregator`) |
| **Main Functions** | `calculate_session_scorecard()`, `format_scorecard_response()`, `_calculate_next_difficulty()`, `_get_progression_reason()` |
| **Called By** | `evaluation.py` endpoints, `sessions.py` endpoints |
| **Calls Into** | `InterviewSession`, `InterviewAnswer`, `InterviewQuestion` models |
| **Status** | Active |
| **Importance** | Critical |

---

## Phase 5 — Central Entry Points

| # | Entry Point | File | Function | Description |
|---|-------------|------|----------|-------------|
| 1 | **Main Question Generation** | `backend/app/services/rag/rag_pipeline.py` | `generate_grounded_question()` | Main pipeline entry for grounded question generation |
| 2 | **Technical Skill Selection** | `backend/app/services/question_bank_service.py` | `select_questions_for_candidate()` | Selects 3 questions from bank for Q1-Q3 |
| 3 | **Project Question Generation** | `backend/app/services/adaptive_selection_service.py` | `determine_next_question_target()` + `rag_pipeline.py:generate_grounded_question()` | Adaptive selection + RAG generation for Q4-Q6 |
| 4 | **Background Generation** | `backend/app/services/generation_job_manager.py` | `get_or_create_job()` | Single-flight background job manager |
| 5 | **Progressive Generation Trigger** | `backend/app/services/adaptive_selection_service.py` | `background_generate_project_question()` | Triggered after Q1, Q2, Q3 |
| 6 | **Main Answer Evaluation** | `backend/app/services/evaluation/evaluator.py` | `evaluate_answer()` | Full evaluation pipeline |
| 7 | **Answer Submission API** | `backend/app/api/v1/endpoints/evaluation.py` | `submit_and_evaluate_answer()` | POST /evaluation/submit |
| 8 | **Main LLM Provider** | `backend/app/services/llm/factory.py` | `get_llm_provider()` | Returns Gemini/OpenAI/Mock provider |
| 9 | **Question Validation** | `backend/app/services/rag/validator.py` | `validate()` | Pre-LLM deterministic validation |
| 10 | **Evaluation Validation** | `backend/app/services/evaluation/evaluator.py` | `_parse_evaluation_output()` | Pydantic schema validation |
| 11 | **Session Sequencing** | `backend/app/services/adaptive_selection_service.py` | `determine_next_question_target()` | Adaptive strategy selection |
| 12 | **Session Completion** | `backend/app/services/evaluation/scorecard.py` | `calculate_session_scorecard()` | Scorecard + difficulty progression |

---

## Phase 6 — Duplicate/Legacy Implementations

### 6.1 Identified Issues

| Issue | Location | Details |
|-------|----------|---------|
| **Missing Function** | `background_refill_backup_pool` | Referenced in 5 places across `adaptive_selection_service.py` and `evaluator.py` but **NOT DEFINED ANYWHERE** - will cause runtime ImportError/AttributeError |
| **Duplicate Question Generation Paths** | `rag_pipeline.py` vs `adaptive_selection_service.py` | Both have question generation logic; `rag_pipeline.py` is the canonical path but `adaptive_selection_service.py` also calls `rag_pipeline.py` - not truly duplicate but layered |
| **Multiple LLM Providers** | `gemini.py`, `openai.py`, `mock.py`, `fake.py` | 4 providers; only `gemini.py` and `openai.py` are production; `fake.py` has complex prompt parsing logic that duplicates logic in `generator.py` |
| **Legacy Question Generation** | `adaptive_selection_service.py:select_and_generate_next_question()` | Contains both legacy sync path and new async job-based path; complex conditional logic |
| **Duplicate Validation** | `validator.py` + `generator.py:_parse_single_candidate()` | Both do citation validation; `generator.py` does post-LLM parsing validation, `validator.py` does pre-LLM validation |

### 6.2 The `background_refill_backup_pool` Error

**Location:** Referenced but not defined

**References:**
1. `backend/app/services/adaptive_selection_service.py:2206` - `background_tasks.add_task(background_refill_backup_pool, session.id)`
2. `backend/app/services/evaluation/evaluator.py:225` - Import from `adaptive_selection_service`
3. `backend/app/services/evaluation/evaluator.py:234` - `background_tasks.add_task(background_refill_backup_pool, sess.id)`
4. `backend/app/services/evaluation/evaluator.py:487` - Import from `adaptive_selection_service`
5. `backend/app/services/evaluation/evaluator.py:496` - `background_tasks.add_task(background_refill_backup_pool, sess.id)`

**Impact:** Runtime ImportError/AttributeError when these background tasks are scheduled. The function is imported from `adaptive_selection_service` but never defined there.

**Likely Intent:** Refill backup question pool for adaptive selection after questions are consumed.

---

## Phase 7 — Frontend to Backend Connection Map

| Frontend Action | Frontend File | Function | Backend Endpoint | Backend Service |
|-----------------|---------------|----------|------------------|-----------------|
| Start Interview | `InterviewEntry.jsx` | `handleStart()` | `POST /api/v1/sessions/start` | `session_service.start_interview()` |
| Resume Interview | `InterviewEntry.jsx` | click "Resume Interview" | `POST /api/v1/sessions/{id}/start` | `session_service.start_interview()` |
| Fetch Question | `InterviewSession.jsx` | `useEffect` + `fetchNextQuestion()` | `POST /api/v1/sessions/{id}/next-question` | `adaptive_selection_engine.select_and_generate_next_question()` |
| Poll Generation Job | `InterviewSession.jsx` | `pollGenerationJob()` | `GET /api/v1/sessions/{id}/generation-job/{job_id}` | `generation_job_manager.get_job_status()` |
| Submit Answer | `InterviewSession.jsx` | `handleSubmit()` | `POST /api/v1/evaluation/submit` | `answer_evaluator.evaluate_answer()` |
| Fetch Evaluation | Auto after submit | Response from submit | Response from `/evaluation/submit` | `answer_evaluator.evaluate_answer()` |
| Fetch Session State | `InterviewSession.jsx` | `useEffect` + `fetchInterviewState()` | `GET /api/v1/sessions/{id}/state` | `session_service.get_interview_state()` |
| End Interview | `InterviewSession.jsx` | `handleEndInterview()` | `POST /api/v1/sessions/{id}/end` | `session_service.end_interview()` |
| View Scorecard | `InterviewSession.jsx` | `handleViewScorecard()` | `GET /api/v1/sessions/{id}/scorecard` | `scorecard_aggregator.calculate_session_scorecard()` |
| View Knowledge State | `InterviewSession.jsx` | `fetchKnowledgeState()` | `GET /api/v1/sessions/{id}/knowledge-state` | `session_service.get_candidate_knowledge_state()` |

---

## Phase 8 — LLM Invocation Audit

### 8.1 Question Generation Invocations

| # | File | Function | Provider | Model | Async/Sync | Purpose |
|---|------|----------|----------|-------|------------|---------|
| 1 | `generator.py:generate_candidates()` | `provider.generate_structured()` | Gemini/OpenAI/Mock | Config: `LLM_MODEL_NAME` (default gemini-1.5-pro) | Async (via `generate_structured`) | Generate batch of candidate questions |
| 2 | `generator.py:generate()` | `generate_candidates(count=1)` | Same | Same | Async | Single question generation |

### 8.2 Answer Evaluation Invocations

| # | File | Function | Provider | Model | Async/Sync | Purpose |
|---|------|----------|----------|-------|------------|---------|
| 1 | `evaluator.py:evaluate_answer()` | `provider.generate_structured()` | Gemini/OpenAI/Mock | Config: `EVALUATION_MODEL_NAME` (default gemini-1.5-flash) | Async | Full rubric evaluation |
| 2 | `evaluator.py:evaluate_answer()` (fast path) | Same | Same | Same | Async | Refusal/empty answer fast path |

### 8.3 Embedding Generation

| # | File | Function | Provider | Model | Purpose |
|---|------|----------|----------|-------|---------|
| 1 | `embedding_service.py` | `generate_embeddings()` | Provider-specific | `EMBEDDING_MODEL_NAME` | Vector embeddings for chunks |

### 8.4 LLM Configuration

| Setting | Source | Default |
|---------|--------|---------|
| `LLM_PROVIDER` | `.env` | `gemini` |
| `LLM_MODEL_NAME` | `.env` | `gemini-1.5-pro` |
| `EVALUATION_MODEL_NAME` | `.env` | `gemini-1.5-flash` |
| `EMBEDDING_MODEL_NAME` | `.env` | `text-embedding-3-small` |
| `LLM_API_KEY` | `.env` | Required |
| `LLM_TEMPERATURE` | Code | `0.2` (generation), `0.2` (evaluation) |

---

## Phase 9 — Database Model/Table Dependencies

### 9.1 Core Interview Tables

| Table | Model | Key Fields | Primary Use |
|-------|-------|------------|-------------|
| `interview_sessions` | `InterviewSession` | id, user_id, resume_id, status, current_difficulty, overall_score, session_state | Session lifecycle |
| `interview_questions` | `InterviewQuestion` | id, session_id, resume_id, question_text, category, difficulty, question_type, target_project, evidence_ids, validation_details | Generated questions |
| `interview_answers` | `InterviewAnswer` | id, question_id, session_id, candidate_answer, scores, feedback, evaluation_metadata | Candidate responses |

### 9.2 Question Bank Tables

| Table | Model | Key Fields |
|-------|-------|------------|
| `question_bank_questions` | `QuestionBankQuestion` | question_id, skill, topic, difficulty_level, question, expected_concepts, evaluation_rubric |
| `question_bank_import_logs` | `QuestionBankImportLog` | source_file, imported_count, errors |
| `candidate_question_history` | `CandidateQuestionHistory` | candidate_id, question_bank_question_id, session_id, score |

### 9.3 RAG/Resume Tables

| Table | Model | Key Fields |
|-------|-------|------------|
| `resumes` | `Resume` | id, user_id, filename, raw_text, detected_sections |
| `resume_skills` | `ResumeSkill` | resume_id, skill_id, extraction_confidence |
| `skills` | `Skill` | name, category |
| `relationships` | `Relationship` | resume_id, source_entity, relation_type, target_entity, context_entity, section |
| `resume_chunks` | `ResumeChunk` | chunk_id, resume_id, section, project, chunk_text, embedding |
| `resume_claims` | `ResumeClaim` | resume_id, claim_id, claim_text, project, target_entity, evidence_text |

### 9.4 Knowledge State Tables (JSON in session_state)

| Key | Structure |
|-----|-----------|
| `knowledge_state.topics` | Dict[topic_name, {mastery_score, confidence, coverage_status, ...}] |
| `knowledge_state.projects` | Dict[project_name, {architecture_understanding, implementation_understanding, ...}] |
| `knowledge_state.relationships` | List[{source_entity, target_entity, status, demonstrated_understanding, ...}] |
| `knowledge_state.claims` | List[{claim_id, status, confidence, ...}] |
| `knowledge_state.knowledge_gaps` | List[{topic, description, severity, is_addressed, ...}] |

---

## Phase 10 — Background Job Architecture

### 10.1 Generation Job Manager (`generation_job_manager.py`)

- **Single-flight guarantee:** Exactly one job per (session_id, state_version)
- **States:** IN_PROGRESS → COMPLETED/FAILED
- **Timeout:** `GENERATION_JOB_TIMEOUT_SECONDS` (default 45s)
- **HTTP Wait:** `HTTP_WAIT_SECONDS` (default 15s) - returns PREPARING if exceeded
- **Deduplication:** Concurrent requests attach to same job
- **Recovery:** Reuses completed job if < 60s old

### 10.2 Background Triggers

| Trigger | Function | When |
|-------|----------|------|
| After Q1 answer | `background_generate_project_question(session.id, version, 0)` | Generate Q4 |
| After Q2 answer | `background_generate_project_question(session.id, version, 1)` | Generate Q5 |
| After Q3 answer | `background_generate_project_question(session.id, version, 2)` | Generate Q6 |
| Prefetch next question | `background_prefetch_next_question()` | After any question served |

### 10.3 Missing Function

**`background_refill_backup_pool`** - Referenced but **NOT DEFINED** (see Phase 6.2)

---

## Phase 11 — Legacy/Uncertain Files

| File | Status | Notes |
|------|--------|-------|
| `backend/app/services/llm/fake.py` | Uncertain | Complex prompt-parsing fake provider; duplicates logic in `generator.py`; used only in tests |
| `backend/app/services/llm/mock.py` | Active (Test) | Simple mock provider for unit tests |
| `backend/app/services/rag/baseline_generator.py` | Uncertain | Legacy baseline generator; may be unused |
| `backend/app/services/relationship_baseline.py` | Uncertain | Baseline relationship extraction; may be superseded by `relationship_service.py` |
| `backend/tests/test_evaluation_rubric.py` | Active (Test) | Comprehensive rubric tests |
| `backend/tests/test_phase1_6_generation_jobs.py` | Active (Test) | Generation job tests |
| `backend/tests/test_hardening_task*.py` | Active (Test) | Hardening tests for specific tasks |

---

## Phase 12 — Dependency Graph

```
Resume Upload
    │
    ▼
resume_service.py (parsing, sections)
    │
    ├──▶ entity_service.py (skills)
    ├──▶ relationship_service.py (projects + relationships + claims)
    │
    ▼
chunking_service.py (skills + projects chunks)
    │
    ▼
retrievers.py (BM25 + Vector + Hybrid)
    │
    ▼
rag_pipeline.py ◀── adaptive_selection_service.py
    │                    │
    ├──▶ generator.py ──▶ LLM Provider
    ├──▶ validator.py
    │
    ▼
InterviewQuestion (DB)
    │
    ▼
Session (InterviewSession)
    │
    ├──▶ /next-question ──▶ adaptive_selection_service
    │                          │
    │                          ├── Skills Phase: question_bank_service
    │                          └── Projects Phase: rag_pipeline
    │
    ├──▶ Background Jobs ──▶ generation_job_manager
    │
    └──▶ Answer Submit ──▶ evaluator.py
                              │
                              ├──▶ contradiction_analyzer.py
                              ├──▶ injection_guard.py
                              ├──▶ LLM Provider
                              │
                              ▼
                          InterviewAnswer (DB)
                              │
                              ▼
                          knowledge_state_service.py
                              │
                              ▼
                          scorecard_aggregator.py
```

---

## Phase 13 — Refactoring Candidates

### Safe to Refactor (Well-tested, isolated)

| File | Reason |
|------|--------|
| `backend/app/services/llm/fake.py` | Test-only, complex duplicate logic |
| `backend/app/services/llm/mock.py` | Simple mock, could be simplified |
| `backend/app/services/question_bank_service.py` | Well-defined interface, good test coverage |
| `backend/app/services/question_bank_seed.json` | Data file, easy to extend |

### Must Not Change Without Deep Understanding

| File | Reason |
|------|--------|
| `backend/app/services/adaptive_selection_service.py` | 2675 lines, core adaptive logic, complex state machine |
| `backend/app/services/rag/rag_pipeline.py` | Core generation pipeline, many dependencies |
| `backend/app/services/evaluation/evaluator.py` | Core evaluation logic, contradiction handling, knowledge state updates |
| `backend/app/services/knowledge_state_service.py` | 1100+ lines, complex state machine, gap logic |
| `backend/app/services/rag/generator.py` | Prompt construction, citation validation, LLM integration |
| `backend/app/services/generation_job_manager.py` | Single-flight semantics, concurrency control |

---

## Phase 14 — Architectural Uncertainties Requiring Runtime Verification

| # | Uncertainty | Impact |
|---|-------------|--------|
| 1 | `background_refill_backup_pool` missing | Runtime errors when background tasks fire |
| 2 | Real LLM provider latency/cost | Production cost/latency unknown (tests use mock) |
| 3 | Vector retrieval quality at scale | BM25 + hybrid may need tuning for large corpora |
| 4 | Knowledge state reconciliation under concurrency | Race conditions possible during parallel evaluations |
| 5 | Question bank coverage for non-Java skills | Only Java has full 32-question coverage; others may be sparse |
| 6 | Progressive generation race condition | Q4-Q6 generation triggered after answers; session state version must match |
| 7 | LLM provider failover | Only single provider configured; no fallback chain implemented |

---

## Final Summary

### Totals

| Category | Count |
|----------|-------|
| **Question Generation Files** | 18 core files |
| **Answer Evaluation Files** | 11 core files |
| **Shared Dependency Files** | 9 files (models, schemas, canonicalizer, config) |
| **Frontend Files** | 3 main components |

### Key Entry Points

| Role | File | Function |
|------|------|----------|
| **Main Generation** | `rag_pipeline.py` | `generate_grounded_question()` |
| **Skill Selection** | `question_bank_service.py` | `select_questions_for_candidate()` |
| **Project Generation** | `adaptive_selection_service.py` + `rag_pipeline.py` | `determine_next_question_target()` + `generate_grounded_question()` |
| **Background Generation** | `generation_job_manager.py` | `get_or_create_job()` |
| **Main Evaluation** | `evaluator.py` | `evaluate_answer()` |
| **Answer Submission** | `evaluation.py` (API) | `submit_and_evaluate_answer()` |

### Background Generation Files

| File | Role |
|------|------|
| `generation_job_manager.py` | Single-flight job manager |
| `adaptive_selection_service.py` | `background_generate_project_question()`, `background_prefetch_next_question()` |
| `evaluator.py` | Triggers progressive generation after evaluation |

### Duplicate/Legacy Pipelines Found

1. **`background_refill_backup_pool`** - Referenced 5x, **NOT DEFINED** (critical bug)
2. **Multiple LLM providers** - 4 providers, only 2 production-ready
3. **Legacy sync path** in `adaptive_selection_service.py:select_and_generate_next_question()` - coexists with new async job path

---

### Report Location

`INTERVAI_QUESTION_GENERATION_EVALUATION_ARCHITECTURE_AUDIT.md` (this file)

---

**End of Audit Report**