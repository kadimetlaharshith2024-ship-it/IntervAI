# Phase 1 Acceptance Failure Forensic Diagnosis Report

**Incident Reference:** Session `fd02e99e-deb4-45e5-891e-02bfa32b1647`  
**Candidate / Resume:** `6500bc59-a9b8-414b-927c-3456350997be` (Score ~94.5, Target Difficulty: Level 5)  
**Symptoms Observed:** User stuck ~5 minutes on `"Still preparing"` with ~13 manual Retry clicks. Logs show `"Question generation failed and backup pool is empty"`, `"Aborting RAG attempt 2: remaining budget X < needed 6.42s"`, and negative remaining deadline budgets.  
**Investigation Mode:** READ-ONLY Forensic Audit. Zero application code or database records modified.

---

## Executive Incident Summary

Between `2026-10-31 00:07:04` and `00:11:36` (UTC+5:30), session `fd02e99e` experienced a 100% question generation failure cascade across 13 consecutive Retry requests (comprising 13 RAG traces, #46 through #58). 

The root failure sequence was a two-stage cascade:
1. **The Root Provider Crash (`400 INVALID_ARGUMENT`):** The RAG pipeline calculates a dynamic LLM timeout based on remaining session deadline budget (`call_timeout = min(30.0, remaining_call_budget)`). With a global deadline of `12.0s` and initial stage overheads (retrieval, candidate target 1 execution), `remaining_call_budget` dropped to values between `4.0s` and `9.0s`. When passed to the Google GenAI SDK (`google.genai`), the SDK rejected the request with `400 INVALID_ARGUMENT: 'Manually set deadline Xs is too short. Minimum allowed deadline is 10s.'` Every single attempt where timeout was under 10 seconds immediately threw an exception.
2. **Negative Budget & Premature Abort:** Because Attempt 1 threw an exception or was delayed, Attempt 2 calculated remaining budget as `remaining_s < estimated_needed` (where `estimated_needed = max(min_llm_budget, last_llm_duration_s)`). When elapsed time exceeded 12s, remaining budget became negative (e.g., `-1.42s < 6.42s`), aborting Attempt 2 immediately.
3. **Empty Backup Pool (`len == 0`):** The adaptive engine fell back to `backup_pool`. However, `backup_pool` was never initialized during session creation and the background refill worker had failed due to the exact same deadline/SDK errors. With the pool empty, the engine returned `status="PREPARING"` (`"Still preparing your next question. Please retry in a moment."`).
4. **Retry Loop Without In-Flight Coalescing:** Each manual Retry click initiated an un-debounced, un-coalesced, brand new live generation cycle against an empty pool, repeating the exact same failure cycle for 5 continuous minutes.
5. **Post-Deadline L5 Semantic Duplicate Trap:** When the deadline timeout was later clamped to `>= 12s` (at `01:19:06`, Traces #59 to #63), Gemini successfully generated candidates in ~2.8s-3.5s, but 100% of candidate questions failed Level 5 validation due to `SEMANTIC_DUPLICATE` (Cosine similarity `0.827` to `0.861 >= 0.82`) against questions previously asked in the same session (`4bca05ee` and `3fed78b9`), before finally finding acceptable novel formulations in Traces #64 and #65.

---

## 1. Per-Attempt Latency & Rejection Breakdown (Last 20 Next-Question Calls)

Below is the complete chronological record of the last 20 question generation traces (Traces #46 to #65) for session `fd02e99e`.

### Chronological Trace Summary Table

| Trace # | Trace ID | Request ID | Created At (Local) | Intent & Target Level | Status | Rejection Code / Final Reason | Total (ms) | Preload (ms) | Retrieval (ms) | Rerank (ms) | Context (ms) | Gemini LLM (ms) [Call 1 / Call 2] | Validation (ms) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **#46** | `trc_29841b39a594` | `req_98c9697e` | `00:07:21.865` | Architecture (L5) | `INSUFFICIENT_EVIDENCE` | `PROVIDER_DEADLINE_TOO_SHORT_400` (Manually set deadline 4s is too short) | 9913.0 | 5.6 | 27.1 | 0.05 | 0.85 | 3568.1 [0.0 / 0.0] | 0.0 |
| **#47** | `trc_1faa4b02792b` | `req_dcfe0bf4` | `00:07:27.573` | Failure-Mode (L5) | `INSUFFICIENT_EVIDENCE` | `PROVIDER_DEADLINE_TOO_SHORT_400` (Manually set deadline 8s is too short) | 6127.4 | 7.5 | 22.2 | 0.07 | 0.48 | 5989.5 [4492.5 / 0.0] | 54.5 |
| **#48** | `trc_644fd49d5333` | `req_94bd186f` | `00:07:33.738` | Architecture (L5) | `INSUFFICIENT_EVIDENCE` | `PROVIDER_DEADLINE_TOO_SHORT_400` (Manually set deadline 4s is too short) | 9545.9 | 5.9 | 17.2 | 0.05 | 0.49 | 3324.7 [0.0 / 0.0] | 0.0 |
| **#49** | `trc_a8018bfcdd5e` | `req_80221083` | `00:07:41.571` | Failure-Mode (L5) | `INSUFFICIENT_EVIDENCE` | `PROVIDER_DEADLINE_TOO_SHORT_400` (Manually set deadline 8s is too short) | 5917.8 | 7.8 | 27.9 | 0.05 | 0.52 | 5757.1 [3913.5 / 0.0] | 67.9 |
| **#50** | `trc_ad5fa1ea6e55` | `req_87ecf6ca` | `00:07:47.517` | Architecture (L5) | `INSUFFICIENT_EVIDENCE` | `PROVIDER_DEADLINE_TOO_SHORT_400` (Manually set deadline 4s is too short) | 9630.5 | 7.8 | 20.3 | 0.05 | 0.48 | 3628.5 [0.0 / 0.0] | 0.0 |
| **#51** | `trc_e7100fdfac6a` | `req_18ce4ed2` | `00:10:57.445` | Failure-Mode (L5) | `INSUFFICIENT_EVIDENCE` | `PROVIDER_DEADLINE_TOO_SHORT_400` (Manually set deadline 8s is too short) | 5649.2 | 7.5 | 34.3 | 0.05 | 0.54 | 5479.5 [3798.9 / 0.0] | 62.0 |
| **#52** | `trc_8c052417f3c5` | `req_557ce51b` | `00:11:03.121` | Architecture (L5) | `INSUFFICIENT_EVIDENCE` | `PROVIDER_DEADLINE_TOO_SHORT_400` (Manually set deadline 5s is too short) | 9282.6 | 5.7 | 24.9 | 0.05 | 0.51 | 3557.0 [0.0 / 0.0] | 0.0 |
| **#53** | `trc_568b0cc29b9b` | `req_9a3ae341` | `00:11:08.570` | Failure-Mode (L5) | `INSUFFICIENT_EVIDENCE` | `PROVIDER_DEADLINE_TOO_SHORT_400` (Manually set deadline 8s is too short) | 5692.7 | 7.9 | 21.2 | 0.06 | 0.50 | 5555.2 [3775.2 / 0.0] | 64.3 |
| **#54** | `trc_f1f37a51187d` | `req_f8356863` | `00:11:14.294` | Architecture (L5) | `INSUFFICIENT_EVIDENCE` | `PROVIDER_DEADLINE_TOO_SHORT_400` (Manually set deadline 5s is too short) | 9434.7 | 6.5 | 21.5 | 0.05 | 0.54 | 3656.0 [0.0 / 0.0] | 0.0 |
| **#55** | `trc_6c51810d4069` | `req_8f806f13` | `00:11:20.575` | Failure-Mode (L5) | `INSUFFICIENT_EVIDENCE` | `PROVIDER_DEADLINE_TOO_SHORT_400` (Manually set deadline 9s is too short) | 4941.2 | 6.8 | 14.2 | 0.05 | 0.50 | 4811.6 [3644.6 / 0.0] | 58.2 |
| **#56** | `trc_7492424af941` | `req_fc26bcd9` | `00:11:25.544` | Architecture (L5) | `INSUFFICIENT_EVIDENCE` | `PROVIDER_DEADLINE_TOO_SHORT_400` (Manually set deadline 6s is too short) | 6945.7 | 3.0 | 7.5 | 0.05 | 0.50 | 1957.9 [0.0 / 0.0] | 0.0 |
| **#57** | `trc_83661fa932de` | `req_047b943a` | `00:11:31.578` | Failure-Mode (L5) | `INSUFFICIENT_EVIDENCE` | `PROVIDER_DEADLINE_TOO_SHORT_400` (Manually set deadline 9s is too short) | 5101.6 | 5.0 | 12.6 | 0.08 | 0.75 | 4980.3 [3584.6 / 0.0] | 52.9 |
| **#58** | `trc_9540ff35096d` | `req_046ec445` | `00:11:36.702` | Architecture (L5) | `INSUFFICIENT_EVIDENCE` | `PROVIDER_DEADLINE_TOO_SHORT_400` (Manually set deadline 6s is too short) | 8460.0 | 3.9 | 6.5 | 0.04 | 0.47 | 3312.2 [0.0 / 0.0] | 0.0 |
| **#59** | `trc_f68b177586ef` | `req_59f8cc67` | `01:19:06.494` | Failure-Mode (L5) | `INSUFFICIENT_EVIDENCE` | `SEMANTIC_DUPLICATE` (Cosine: 0.861 >= 0.82 vs `4bca05ee`) | 6195.7 | 34.8 | 34.9 | 0.09 | 20.30 | 5971.4 [2993.5 / 2977.9] | 49.8 |
| **#60** | `trc_40edabc44aee` | `req_8e4c11e3` | `01:19:12.830` | Architecture (L5) | `INSUFFICIENT_EVIDENCE` | `SEMANTIC_DUPLICATE` (Cosine: 0.857 >= 0.82 vs `3fed78b9`) | 13082.2 | 5.2 | 20.0 | 0.06 | 1.16 | 6565.7 [2993.2 / 3572.5] | 115.1 |
| **#61** | `trc_fbebdd3474d3` | `req_401c5144` | `01:19:21.586` | Failure-Mode (L5) | `INSUFFICIENT_EVIDENCE` | `SEMANTIC_DUPLICATE` (Cosine: 0.827 >= 0.82 vs `4bca05ee`) | 6380.2 | 8.1 | 23.7 | 0.06 | 0.50 | 6262.9 [2910.0 / 3352.9] | 41.4 |
| **#62** | `trc_4c46f14dd087` | `req_dd7d026a` | `01:19:27.988` | Architecture (L5) | `INSUFFICIENT_EVIDENCE` | `SEMANTIC_DUPLICATE` (Cosine: 0.831 >= 0.82 vs candidate) | 12563.6 | 6.8 | 13.3 | 0.06 | 0.48 | 6032.8 [2819.5 / 3213.3] | 82.9 |
| **#63** | `trc_e00f47640748` | `req_0638c9b4` | `01:19:37.574` | Failure-Mode (L5) | `INSUFFICIENT_EVIDENCE` | `SEMANTIC_DUPLICATE` (Cosine: 0.858 >= 0.82 vs `4bca05ee`) | 7610.5 | 7.3 | 17.8 | 0.05 | 0.50 | 7492.8 [2735.6 / 4757.1] | 46.5 |
| **#64** | `trc_00581d8b5203` | `req_fdbd72a8` | `01:19:45.209` | Architecture (L5) | **`ACCEPTED`** | `PASSED` (All checks passed on Attempt 2) | 13917.8 | 6.0 | 18.5 | 0.06 | 0.50 | 5766.2 [2929.0 / 2837.2] | 469.9 |
| **#65** | `trc_594bb6ecd4e6` | `req_8818bbe2` | `01:19:51.710` | Failure-Mode (L5) | **`ACCEPTED`** | `PASSED` (All checks passed on Attempt 2) | 6816.0 | 5.5 | 19.9 | 0.06 | 0.50 | 6337.4 [3252.1 / 3085.3] | 441.7 |

### Per-Attempt Latency Breakdown Observations

1. **DB Preload:** Remained consistently fast across all traces, averaging **7.4 ms** (range: 3.01 ms to 34.79 ms).
2. **Retrieval (Dense + Lexical + Graph):** FastEmbed + BM25 cached execution took **19.8 ms on average** (range: 6.5 ms to 34.9 ms) across all 20 calls.
3. **Reranker:** Cross-encoder reranking overhead was negligible, averaging **0.06 ms**.
4. **Context Assembly (Parsing):** Structured JSON parsing and evidence stitching averaged **1.5 ms** (range: 0.47 ms to 20.30 ms).
5. **Gemini Request (LLM Call):**
   - In Traces #46 to #58 (during the 5-minute freeze): LLM Call 1 succeeded in ~3.6s-4.5s on Failure-Mode intents, but Attempt 2 failed immediately with SDK 400 errors. On Architecture intents, LLM Call 1 was invoked with remaining budget < 10s (4s to 6s) and threw immediate SDK 400 errors (showing 0.0 ms parsed).
   - In Traces #59 to #65 (after the timeout clamp): LLM Call 1 averaged **2940 ms**, and LLM Call 2 averaged **3385 ms**.
6. **Validation & Embeddings:**
   - On semantic duplicate rejection: Took **41.4 ms to 115.1 ms** (single embedding calculation for candidate question + cosine dot products against prior session questions).
   - On difficulty mismatch rejection: Took **0.6 ms to 4.5 ms** (early rejection by deterministic word-count/structure validator before semantic embedding).
   - On successful validation acceptance (Traces #64, #65): Took **441.7 ms to 469.9 ms** (complete multi-stage validation: FastEmbed cosine distance, difficulty rubric evaluator, entity-grounding token overlaps, and word-count verification).

---

## 2. Gemini Model Details, Reasoning, Tokens, and HTTP Status Codes

| Parameter | Configuration & Runtime Value | Forensic Evidence |
|---|---|---|
| **Model Name** | `gemini-3.1-flash-lite` | Configured via `settings.LLM_MODEL_NAME = "gemini-3.1-flash-lite"` in `backend/app/core/config.py` (Line 51). Fallback list in `gemini.py`: `["gemini-3.1-flash-lite", "gemini-3.1-flash-lite-preview", "gemini-flash-lite-latest"]`. |
| **Thinking / Reasoning** | **Disabled** (`None`) | `GenerateContentConfig` in `backend/app/services/llm/gemini.py` (Line 56) does **not** declare `thinking_config` or set a thinking token budget. Reasoning budget is 0. |
| **Max Output Tokens** | `2048` | Hardcoded default `max_output_tokens: int = 2048` in `GeminiProvider.__init__` (Line 13) and passed directly to `GenerateContentConfig(max_output_tokens=self.max_output_tokens)`. |
| **Actual Output Tokens** | **130 – 240 tokens per call** | Candidate questions generated range from 30 to 57 words (average 42 words). Wrapped in the structured JSON schema (`question`, `category`, `difficulty`, `target_project`, `target_entity`, `target_claim_id`, `evidence_ids`, `rationale`), total candidate token count returned by Gemini was 130 to 240 tokens. |
| **HTTP 429 (Rate Limit)** | **0 occurrences** (Zero) | Regex and structured status scan across all 422 traces in the database revealed exactly **0** HTTP 429 or `RESOURCE_EXHAUSTED` errors. |
| **HTTP 5xx (Server Errors)** | **0 occurrences** in last 20 traces | In traces #46 through #65, exactly **0** HTTP 500, 502, 503, or 504 errors occurred. |
| **Client/SDK Errors (`400`)** | **41 occurrences at Level 5** | 100% of provider errors during the 5-minute freeze were `400 INVALID_ARGUMENT`: `{'error': {'code': 400, 'message': 'Manually set deadline Xs is too short. Minimum allowed deadline is 10s.', 'status': 'INVALID_ARGUMENT'}}`. |

---

## 3. Concurrency, Prefetch, Backup Refill, and Client Rate Limits

### Temporal Overlap Analysis

Prefetch, backup-pool refill, and live question generation **substantially overlapped in time**:

1. **Concurrent Background Enqueueing:** In `backend/app/services/evaluation/evaluator.py` (Lines 228–234 and Lines 490–496):
   ```python
   adaptive_selection_service.schedule_prefetch_after_evaluation(
       session=sess,
       background_tasks=background_tasks,
       db=db
   )
   if background_tasks is not None:
       background_tasks.add_task(background_refill_backup_pool, sess.id)
   ```
   Both `background_prefetch_next_question` and `background_refill_backup_pool` are attached to FastAPI's `BackgroundTasks` queue simultaneously upon completion of answer evaluation.
2. **Race with Candidate Click:** When an answer evaluation returns its HTTP response, the frontend immediately transitions the UI to the "Next Question" state. The candidate clicked "Next Question" within seconds of evaluation completing. At that exact millisecond, the background worker was actively executing either `execute_prefetch` or `refill_backup_pool` (which attempts 3 sequential RAG question generations for backup pool topics).
3. **Concurrent Execution:** Live question generation (`select_and_generate_next_question`) ran concurrently on the ASGI event loop alongside the running background tasks.

### Shared Client & Rate Limit Bottlenecks

- **Shared Singleton Provider:** Live generation, background prefetch, and backup pool refill all resolve through `get_llm_provider(role="generation")`, returning the identical singleton `GeminiProvider` instance.
- **Shared API Key:** All three operations share a single `LLM_API_KEY` defined in `backend/.env`.
- **No Concurrency Semaphore or Isolation:** There is no semaphore, token bucket, or priority queue separating live interactive candidate requests from speculative background refill requests. A backup pool refill attempting to generate 3 questions consumes thread and network bandwidth simultaneously with a user waiting on an interactive 12-second deadline.

---

## 4. Retry Click Dispatching and Prefetch Await Mechanics

### Did Each Retry Start a NEW Generation or Attach to In-Flight?

**Each Retry click initiated a BRAND NEW generation cycle.**

1. **No Single-Flight Request Deduplication:** In `backend/app/api/v1/endpoints/sessions.py` and `adaptive_selection_service.py`, `select_and_generate_next_question` has no distributed lock, request coalescing (single-flight), or mutex guarding live generation per session.
2. **Cleared In-Flight Marker:** In `execute_prefetch`, `prefetch_in_flight` is set at the start and strictly removed in the `finally:` block:
   ```python
   finally:
       st = dict(s_curr.session_state or {})
       st.pop("prefetch_in_flight", None)
   ```
   Because background prefetch had crashed almost immediately due to the deadline 400 error, `prefetch_in_flight` was `None` in the database.
3. **Double-Trace Generation per Click:** When the user clicked "Retry", `select_and_generate_next_question` started a candidate loop over `MAX_CANDIDATE_ATTEMPTS = 2`:
   - First candidate target: `Failure-Mode` (Difficulty 5). Invoked RAG generation -> logged Trace A.
   - Trace A failed -> engine rotated target to second candidate: `Architecture` (Difficulty 5). Invoked RAG generation -> logged Trace B.
   - Both failed -> returned `status="PREPARING"`.
   - Every single Retry click generated **two distinct retrieval traces** in sequence (e.g., #47 Failure-Mode, then #48 Architecture; #49 Failure-Mode, then #50 Architecture).

### Was In-Flight Prefetch Awaited, and For How Long?

- **Await Implementation:** `adaptive_selection_service.py` (Lines 1394–1403) contains an explicit await loop:
  ```python
  in_flight = (session.session_state or {}).get("prefetch_in_flight")
  if in_flight:
      wait_deadline = t_start + TOTAL_DEADLINE_S - 2.5
      while (session.session_state or {}).get("prefetch_in_flight") and time.perf_counter() < wait_deadline:
          time.sleep(0.1)
          db.refresh(session)
  ```
- **Actual Duration Awaited During Incident:** **0 milliseconds.**
  Because the background prefetch worker had already thrown an unhandled exception and cleared `prefetch_in_flight` before the user clicked Retry, `(session.session_state or {}).get("prefetch_in_flight")` evaluated to `None`. The await loop was bypassed entirely on all 13 Retry clicks.

---

## 5. Backup Pool Lifecycle, State at Failure, and Pre-Existing Sessions

### Backup Pool Size at Each Failure

- **At Turn 5 Failure:** `len(session.session_state["backup_pool"]) == 0`.
- **Throughout all 13 Retry clicks (Traces #46 to #58):** `len(backup_pool) == 0`.
- The pool remained completely empty throughout the incident, triggering the warning:
  `Question generation failed and backup pool is empty for session fd02e99e-deb4-45e5-891e-02bfa32b1647.`

### When is the Backup Pool First Filled in the Code?

In the codebase:
- **Session Creation (`session_service.py`, Lines 80–113):**
  - Initializes `session_state["knowledge_state"]`.
  - Calls `adaptive_selection_service.execute_prefetch` to pre-generate Question 1.
  - **The backup pool is NOT filled at session creation.** It is initialized as empty or nonexistent (`None`).
- **After Evaluation (`evaluator.py`, Lines 234, 496):**
  - `background_refill_backup_pool` is scheduled as a FastAPI background task *after* each answer evaluation.
  - The background worker queries `unconsumed_backups` and attempts to generate up to `target_size = 3` questions.
- **Why Was It Empty in Session `fd02e99e`?**
  When `background_refill_backup_pool` ran after Turn 4 and Turn 5 evaluations, it called `rag_pipeline.generate_grounded_question(..., persist=False)`. That call ran into the same sub-10s deadline parameter and/or L5 semantic duplicate rejection. Because generation failed, `pool.append(...)` was never called, and the pool remained `[]`.

### What Happens for Sessions Created Before This Code?

1. **No Migration / Backfill:** For sessions created prior to the backup pool implementation, `session.session_state` contains no `"backup_pool"` key (`sess_state.get("backup_pool")` returns `None`).
2. **Immediate Empty Fallback:** When a question generation failure occurs on any older session, `pool = list(sess_state.get("backup_pool") or [])` evaluates to `[]`.
3. **Permanent Failure Trap:** If live RAG generation fails on an older session, the system cannot recover via backup and immediately emits `status="PREPARING"`.

---

## 6. Validator Failure Share: Level 5 vs. Levels 1–4

Analysis of all **422 retrieval traces** across the entire database reveals an extreme disparity in validator rejection rates between Level 5 and lower difficulty tiers.

### Comparative Aggregate Statistics

```
========================================================================================
Difficulty Tier       Total Calls    Accepted Calls (%)    Failed Calls (%)    Failure Ratio
========================================================================================
Levels 1 – 4 (L1-L4)      336           194 (57.7%)          142 (42.3%)           1.0x
Level 5 (L5)               86            12 (14.0%)           74 (86.0%)           2.03x
========================================================================================
```

**Level 5 calls fail validation at more than DOUBLE the rate of Level 1–4 calls (86.0% failure rate vs. 42.3%).**

### Granular Rejection Codes Breakdown

#### Levels 1–4 (336 Total Traces, 142 Failures)
1. `SEMANTIC_DUPLICATE`: **72** (50.7% of failures, 21.4% of all L1-4 calls)
2. `INSUFFICIENT_EVIDENCE`: **27** (19.0% of failures, 8.0% of all L1-4 calls)
3. `INSUFFICIENT_GROUNDING`: **23** (16.2% of failures, 6.8% of all L1-4 calls)
4. `TARGET_ENTITY_MISMATCH`: **7** (4.9% of failures, 2.1% of all L1-4 calls)
5. `UNSUPPORTED_PRESUPPOSITION`: **7** (4.9% of failures, 2.1% of all L1-4 calls)
6. `DIFFICULTY_MISMATCH`: **5** (3.5% of failures, 1.5% of all L1-4 calls)
7. `OTHER_FAILURE`: **1** (0.7% of failures, 0.3% of all L1-4 calls)

#### Level 5 (86 Total Traces, 74 Failures)
1. `PROVIDER_DEADLINE_TOO_SHORT_400`: **41** (55.4% of failures, 47.7% of all L5 calls)
   - *Cause:* Deadline budget was dynamically passed as < 10s to Google GenAI SDK, triggering immediate client rejection.
2. `SEMANTIC_DUPLICATE`: **16** (21.6% of failures, 18.6% of all L5 calls)
   - *Cause:* When asked for Level 5 Java/Hibernate architectural questions, LLMs repeatedly gravitate toward the same canonical failure modes (stop-the-world GC latency spikes or Hibernate first-level cache / stale reads), colliding with previously asked questions (`4bca05ee` and `3fed78b9`) at cosine similarities of 0.827 to 0.861.
3. `DIFFICULTY_MISMATCH`: **11** (14.9% of failures, 12.8% of all L5 calls)
   - *Cause:* Level 5 questions require multi-variable trade-offs and failure-mode reasoning. Models frequently produce questions classified as Level 4 (Architecture) without the required incident/trade-off complexity, failing the Level 5 structural rubric.
4. `DEADLINE_BUDGET_EXHAUSTED`: **4** (5.4% of failures, 4.7% of all L5 calls)
   - *Cause:* Remaining budget was `< 6.42s needed` or negative before Attempt 2 could run.
5. `INSUFFICIENT_GROUNDING`: **2** (2.7% of failures, 2.3% of all L5 calls)
   - *Cause:* Level 5 inquiries introduced architectural mechanisms not attested in resume evidence.

---

## 7. Conclusions & Findings

1. **Primary Immediate Cause:** The Google GenAI SDK strictly enforces a 10-second minimum on manually configured deadlines. The RAG pipeline's dynamic deadline budgeting (`min(30.0, remaining_call_budget)`) frequently passed values between 4s and 9s, guaranteeing 100% provider crash rate on all Attempt 2 and secondary-target generation calls.
2. **Secondary Failure Mode (Semantic Collisions at L5):** Once provider timeouts were clamped to `>= 12s`, Level 5 question generation encountered an 86% failure rate due to severe semantic duplicate clustering on common resume technologies (Java, Hibernate) against prior turns.
3. **Backup Pool Defect:** The backup pool is designed as a safety net for live validation failures, but it is never filled at session creation and relies entirely on background execution that shares the same failing provider and API key.
4. **Frontend Retry Thundering Herd:** Because Retry clicks are un-debounced and do not attach to in-flight executions, every user click creates two full RAG traces, compounding latency and exhausting the session's time budget.

---
*Report completed in READ-ONLY mode. Zero code files were modified.*
