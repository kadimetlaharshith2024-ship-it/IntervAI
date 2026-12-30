# IntervAI Project Decisions Log

## Decision Format
- **What**: The decision made
- **Why**: Rationale
- **Alternative**: What else was considered
- **Date**: When decided

---

## 2026-12-14: Phase 0 - Database Verification
- **What**: Run real count queries to verify actual question/skill counts before proceeding
- **Why**: Earlier findings were inconsistent (224 questions / 14 skills vs 7 skills x 16 topics). Need ground truth.
- **Alternative**: Trust previous findings (rejected - data inconsistency detected)

## 2026-12-14: Phase 1 - Skill Tables Design
- **What**: Create `skills` and `skill_aliases` tables with proper indexes
- **Why**: Database should be single source of truth; in-memory YAML loading is not scalable
- **Alternative**: Keep YAML-only approach (rejected - doesn't support resolve_skill with fuzzy matching)

## 2026-12-14: Phase 1 - normalize_skill() Implementation
- **What**: Single normalize_skill() function used everywhere (resume parsing, question storage, matching)
- **Why**: Consistency across all skill handling; "reactjs" vs "react.js" vs "react js" must resolve to same canonical
- **Alternative**: Multiple normalization functions per module (rejected - leads to drift)

## 2026-12-14: Phase 3 - Session Creation Zero LLM Calls
- **What**: Session creation must make ZERO LLM calls; Q1-3 from DB only
- **Why**: Current implementation makes LLM calls during session creation causing delays; first 2 questions were project-based
- **Alternative**: Keep LLM calls but optimize (rejected - violates "candidate must never wait" requirement)

## 2026-12-14: Phase 3 - Slot State Machine
- **What**: PENDING -> GENERATING -> READY | FAILED with atomic transitions
- **Why**: Prevent race conditions where two workers generate same slot
- **Alternative**: In-memory locks (rejected - doesn't work across multiple API processes)

## 2026-12-14: Phase 3 - Bounded Wait for Q4
- **What**: Wait ~8s for Q4 READY, then fallback to skill bank question
- **Why**: Candidate must never wait indefinitely or get 500 errors
- **Alternative**: Block until ready (rejected - violates "candidate must never wait")

## 2026-12-14: Concurrency - Worker Pools
- **What**: Bounded ThreadPoolExecutor pools, separate for project gen vs evaluation
- **Why**: Prevent starvation of live-session project generation by evaluation jobs
- **Alternative**: Single pool (rejected - priority inversion risk)

## 2026-12-14: Phase 2 - Seeding Target
- **What**: Target 30 questions per (skill, difficulty) bucket, no hard cap
- **Why**: High default ensures coverage; "no hard cap" allows continuous improvement
- **Alternative**: Fixed 10 per bucket (rejected - insufficient for varied interviews)

## 2026-12-14: Phase 2 - Quality Gates
- **What**: Exact dedupe (normalized_hash), FastEmbed near-duplicate rejection, answerability in 1-3 min
- **Why**: Prevent duplicates and low-quality questions
- **Alternative**: Manual review only (rejected - doesn't scale)

## 2026-12-14: Testing - LLM Mocking
- **What**: All tests mock LLM; no real LLM calls in test suite
- **Why**: Deterministic tests, no API costs, no rate limit issues
- **Alternative**: Real LLM in tests (rejected - flaky, expensive)

## 2026-12-21: Module 5 / Phase 5 - Difficulty Option C (Ramp + Tight Band + MAX_QUESTION_LEVEL=4)
- **What**: Keep the spec's Q1–Q3 ramp `(base-1, base, base+1)` (configurable via `SKILL_SLOT_RAMP_OFFSETS`), clipped to `[MIN_QUESTION_LEVEL, MAX_QUESTION_LEVEL]`. `MAX_QUESTION_LEVEL` defaults to `4` for now; revisit after L5 bank questions are recalibrated to 2–3 minute student answers.
- **Why**: L5 bank questions are not yet calibrated for 2–3 minute student answers, and per-skill ramps previously jumped from L1 to L5 inside one session.
- **Alternative**: Option A (smooth `(base-1, base, base)` ramp, rejected by owner) or Option B (allow L5 immediately, rejected until L5 recalibration).

## 2026-12-21: Module 5 / Phase 5 - Tight Session Band & Band-Aware Fallback
- **What**: Use ONE session base per interview (median of the per-skill levels of the 3 chosen skills, or `overall_level` if fewer than 3). Each skill's own level shifts its slot by at most `±SKILL_SLOT_MAX_SHIFT` (`±1`) from the session base, clamped to `[band_low, band_high]` so the three requested levels never differ by more than 2. If a requested level is missing, prefer nearest level of the same skill inside the band, then another candidate skill inside the band, then common bank skills inside the band (out-of-band only as last resort, still `<= MAX_QUESTION_LEVEL`). Log every fallback.
- **Why**: Keeps difficulty coherent inside a single interview while still reflecting per-skill strengths.
- **Alternative**: Independent per-skill ramps (rejected — caused L1/L1/L5 jump in session `c70fdda2`).

## 2026-12-21: Module 5 / Phase 5 - Skill Selection, Soft Exclusion & Level Update Rules
- **What**: Order candidate skills by resume prominence (stored project tech & evidence mentions + extraction confidence), then least recently tested by this user, then lowercase `canonical_name` tie-break (never DB order). Cross-session question exclusion is SOFT (unseen first, then least recently seen). Per-skill levels update from skill slots (Q1–Q3) ONLY; `overall_level` updates from the whole session score. First-time EWMA initialization must still respect the D4 `±1` step cap relative to `DEFAULT_USER_LEVEL` (`2`). Keep `PROJECT_SPEC` promotion thresholds (`O2`) and hysteresis (`3.0`), all configurable in `config.py`.
- **Why**: Prevents project slots (`Vite`, `Render`) from inflating per-skill levels, eliminates DB-order repetition, and avoids jarring single-interview jumps.
- **Alternative**: Tightening promotion thresholds immediately (rejected by owner — gather real data first).

## 2026-12-21: Module 5 / Phase 5 - Lowercase Skill Keys & Alias Merge (D7)
- **What**: Reversible migration `d7a1b2c3e4f5` enforces lowercase `skills.canonical_name`, preserves proper casing in `display_name`, merges compact-key duplicate skills via aliases, realigns misdirected aliases (e.g., `my-sql` → `mysql`), aligns `question_bank_questions.skill` to lowercase keys, and restores taxonomy categories for core CS subjects/tools marked `Concept`. Lossless snapshot table enables exact `downgrade()`.
- **Why**: Mixed-case and spacing variants (`my sql` vs `mysql`, `Python` vs `python`) split question counts and broke level updates.
- **Alternative**: Direct SQL edits on `intervai` (rejected — violates D13 and Section 11).

## 2026-12-22: Phase 6 Test Cleanup - Removed Obsolete Pre-D4/D5 Test Suites
- **What**: Removed tests covering features superseded by `PROJECT_SPEC` D3–D5 & O1 (`test_duplicate_question_skip_godmode.py`, `test_prefetch_part_c.py`, `test_phase1_backup_pool.py`, `test_simulation_10q.py`, `test_phase7_end_to_end.py`, `test_phase7_score_based_adaptation.py`, `test_phase7_follow_up_intelligence.py`, `test_phase11_overhaul_edge_cases.py::{test_next_question_idempotency_prevents_duplicates, test_duplicate_rejection_falls_back_to_next_eligible_topic_cleanly}`, `test_phase7_safety_reliability_recovery.py::test_rag_generation_failure_handled_gracefully`).
- **Details**:
  - `test_duplicate_question_skip_godmode.py` (7 tests): Tested per-question live-RAG duplicate-skip retry loop for skills phase & pre-O4 `COMPLETED` status on 2 answers; obsolete because skills are selected synchronously from `QuestionBankService` (`O1`/`D4`) and `<4` answered ends as `ABANDONED` (`O4`).
  - `test_prefetch_part_c.py` (5 tests): Tested per-question background RAG prefetch cache invalidation (`PREFETCH_ENABLED`) during adaptive interview turns; obsolete because Q1–Q6 slots are created atomically upfront and Q4–Q6 use background CAS upgrades (`D4`/`D9`).
  - `test_phase1_backup_pool.py` (2 tests): Tested runtime skills backup-pool fallback & `PREPARING` status when adaptive RAG deadlines expired; obsolete because all 6 slots are `READY` immediately on `/start` (`D4`/`D9`).
  - `test_simulation_10q.py` (4 tests): Simulated 10-question mid-session adaptive interviews with per-answer difficulty routing & prefetch; obsolete because interviews are fixed 6-slot plans scored post-completion (`D4`/`D5`).
  - `test_phase7_end_to_end.py` (6 failing + 1 passing = 7 scenarios): Tested pre-D4 multi-turn adaptive follow-ups (`gap_followup`, `difficulty_escalation`, `CONTRADICTION_CLARIFICATION` mid-session, repeated-attempt routing); obsolete under fixed 6-slot sessions & end-only evaluation (`D4`/`D5`).
  - `test_phase7_score_based_adaptation.py` (12 tests): Tested per-answer score-based difficulty shifts inside `AdaptiveSelectionEngine` during an interview; obsolete because difficulty adapts between sessions via `user_skill_levels` (`D4`) after batch completion (`D5`).
  - `test_phase7_follow_up_intelligence.py` (12 tests): Tested dynamic parent-child follow-up generation, gap follow-ups, and RAG skills failure recovery; obsolete because follow-up branching was removed (`D4`/`D5`/`O1`).
  - `test_phase11_overhaul_edge_cases.py::test_next_question_idempotency_prevents_duplicates` & `test_duplicate_rejection_falls_back_to_next_eligible_topic_cleanly`: Tested live RAG `/next-question` idempotency keys and topic-exclusion retries; replaced by fixed-slot `/start`, `/submit`, and `/end` idempotency (`D4`/`D11`).
  - `test_phase7_safety_reliability_recovery.py::test_rag_generation_failure_handled_gracefully`: Tested `INSUFFICIENT_EVIDENCE` when generating skills questions via `rag_pipeline`; obsolete because skills phase is bank-only (`O1`).
  - `test_quality_part_b.py::TestPartBBreadthQuota::test_quota_prefers_unmet_claim_when_budget_is_tight`: Tested the pre-D4 10-question budget `CLAIM_VERIFICATION` quota strategy (`default_max_session_questions=10`); obsolete because D4 replaced dynamic 10-question quotas with fixed 6-slot sessions (Q1–Q3 bank skills, Q4–Q6 `PROJECT_DEPTH`).
- **Why**: Keeping tests for deleted/disabled runtime flows created permanent false failures instead of testing actual D3–D5 behavior.
- **Alternative**: Marking them `skip`/`xfail` (rejected per Phase 6 cleanup rules).

## 2026-12-22: Personalised Learning & Gamification System (Modules L0–L7)
- **What**: Designed and built the end-to-end post-interview learning & gamification system (`LEARNING_GAMIFICATION_SPEC.md`, `LEARNING_GAMIFICATION_MODULES.md`, reversible migrations `f8a9b0c1d2e3` & `f9b0c1d2e3f4`, `backend/app/services/learning/*`, `/api/v1/learning/*`, and `/learning` Saga Map UI).
- **Key Decisions**:
  - Verified 3–5 min active micro-tasks (`score >= 55.0`) instead of passive logins/checkboxes; `GET /today` & `GET /plan` execute zero synchronous LLM calls (`L-D1`, `L-D8`).
  - Weakness extraction runs strictly once per `COMPLETED` session (`>= 4` evaluated answers) using canonical lowercase `skills.id` (`D7`) & `tier == 1` priority, never `ABANDONED` (`L-D2`–`L-D4`).
  - Circular LRU rotation across weaknesses & 6 category-eligible task families with indexed `normalized_hash`, 30-task lookback exclusion, FastEmbed similarity `< 0.80`, and plain-English `<= 35`-word validator (`L-D5`).
  - Append-only `ExpTransaction` ledger with `SELECT ... FOR UPDATE`, non-negative check constraints, server-side `Asia/Kolkata` + `03:00` grace cutoff (`stdlib ZoneInfo` + fixed-offset fallback without adding packages), 1-day auto/manual `50 EXP` streak refill keeping missed tasks queued at the front (`L-D9`–`L-D11`).
  - `Weakness Conqueror` (+`150 EXP`) requires `COMPLETED` sessions, `>= 2` completed tasks on that `skill_id`, and comparable `difficulty >= baseline_difficulty` (`L-D13`).
  - Full-bleed `#0B0F19` 3-biome Candy-Crush-inspired Saga Map (`/learning`) with dual-layer S-curved SVG progress beam, 3D nodes, peer pins, chunky Play/Win/Fail modals, and built-in fallback curriculum so the UI never fails empty (`e54c849`).
- **Alternative**: Putting gamification cards inside `/dashboard` or requiring Framer Motion (`package.json` kept minimal using Tailwind + CSS spring keyframes + Lucide icons).
