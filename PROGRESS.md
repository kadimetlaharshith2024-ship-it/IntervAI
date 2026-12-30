# IntervAI Project Progress

## Current Status Snapshot (2026-12-22)

**Branch:** `fix/phase0-safety` (Modules L0–L7 committed locally after `b03df5e`; never pushed)  
**Live Backend:** Ready to restart cleanly on port 8000 (`intervai` DB migrated to `f9b0c1d2e3f4 (head)`)  
**Working Tree:** Personalised Learning & Gamification Modules L0–L7 verified (`30/30` learning tests, full backend non-live suite `611` items passing cleanly on `intervai_test`, `10/10` frontend Vitest + `vite build`). Older untracked debug scripts/logs left unstaged.

### Module-to-PROJECT_SPEC Phase Mapping

| Module | PROJECT_SPEC Phase | Commit | Status | Notes |
|--------|-------------------|--------|--------|-------|
| Module 0 (Safety guard) | Phase 0: Baseline and safety | `41c2cfb` | DONE | Pytest refuses to run unless target DB is `intervai_test` (`backend/tests/conftest.py`). Pre-M5 backup created: `backend/intervai_backup_before_m5.dump`. |
| Module 1 (Interview flow) | Phase 1: Make the interview flow correct (I-01, I-07, I-10) | `c0bcf79` | DONE & VERIFIED LIVE | Slot-ordered `1 → 6` helper, `current_question` = lowest slot without submitted answer, read-only `GET /state`, slim payloads (`start` ~1.1 KB, `state` ~6.5 KB), idempotent `POST /evaluation/submit`, StrictMode `AbortController`, clean 404 screen, no live feedback/preparing UI. |
| Module 2 (Resume parsing & scope) | Phase 2: Resume parsing and stored data (I-03) | `a572c43` | DONE & VERIFIED | Inlined layout-based parser in `relationship_service.py`, supports `U+FFFD` + other bullets, one-line `Title \| tech \|`, dash subtitles, two-line headers, no-tech/no-bullet projects, replace-not-duplicate on re-analysis, strict scope (D6). |
| Module 3 (Post-interview eval, scorecard & levels) | Phase 3: Evaluation after the interview and level updates (I-02, I-11) | `a5bac36` | DONE & VERIFIED LIVE | Parallel bounded-pool evaluator (scores latest answer per slot in place, 3 retries with backoff, idempotent/resumable), non-blocking `end_interview()`, `POST .../retry-evaluation`, UI polling, EWMA hysteresis levels. |
| Module 4 (Project question quality & CAS upgrade) | Phase 4: Project question quality (I-04) | `217eb77` | DONE & VERIFIED LIVE | 11 distinct archetypes (`PROJECT_ARCHETYPES`), eligibility-only baseline templates, structural validator (`validate_project_question`), shared bounded pool with Gemini CAS upgrade. Live session `c70fdda2-89ee-4094-a0b6-eeb6118bcebc` upgraded 3/3 project slots to `source='llm'`, `version=2`. |
| Module 5 (Anti-repeat, Option C difficulty, skills & question bank) | Phase 5: Skills and question bank integrity (I-05, I-06) | `0209350` | DONE | Option C ramp `(base-1, base, base+1)` + tight band (median base, `±1` per-skill shift, span `≤ 2`), `MAX_QUESTION_LEVEL=4` default (configurable), band-aware fallback + logging, prominence→recency→lowercase-key skill ordering, soft cross-session exclusion, fixed `user_skill_level_service.py` (skill slots only + D7 alias resolution + explicit `±1` cap on first EWMA update), reversible migration `d7a1b2c3e4f5` tested on copy DB (`intervai_mig_copy`) and applied to `intervai` (`175→170` skills, `0` non-lowercase, `mysql` merged `12+2→14`, `0` mismatched QB rows), `key_points` + FastEmbed quality gates + completed resumable L2–L4 seeding pass (`182/400` calls, top-40 coverage `677→1,258`, `L2: 245→541`, `L3: 59→262`, `L4: 42→124`, `KP: 4→585`). |
| Module 6 (Full test suite cleanup) | Phase 6: Test suite and tooling (I-08) | `9b296f6`..`b03df5e` | DONE | Selective cleanup & production fixes on `intervai_test` (`-m "not live"`): **581 executed (582 collected, 1 `live` deselected) — 578 passed, 3 skipped, 0 failed, 0 errors** (vs original `c533a7b`: `623 total — 478 passed, 142 failed, 3 skipped, 0 errors`). See Module 6 / Selective Cleanup Breakdown below. |
| Learning & Gamification (Modules L0–L7) | Post-M6 Feature Track (`LEARNING_GAMIFICATION_SPEC.md`) | `a4eb7b2`..`Module L7` | DONE | End-to-end Daily Learning Roadmap, Weakness Extraction (`COMPLETED` only), Circular Rotation + 6 Families (`<=35` words, no hardcoding), TaskEvaluator + CAS Upgrades, Atomic EXP Ledger + Timezone Streaks + 50-EXP Refill, `Weakness Conqueror`, full-bleed `#0B0F19` 3-Biome Candy-Crush Saga Map (`/learning`), additive migrations `f8a9b0c1d2e3` & `f9b0c1d2e3f4` proven on copy DB & applied to `intervai_test` and `intervai`. Verified: **30/30** learning tests (`L0–L7`), **611** non-live backend items passing cleanly (`0` failures), **10/10** frontend Vitest + `vite build`. |
| Module 7 (Security, deploy, backups, docs) | Phase 7: Security, deployment and documents (I-13, I-15, I-16, I-17, D16) | — | PENDING | Key rotation check, deployment, load test, README/deck updates. |

### Verified Live Sessions (`intervai`)
- `21d43512-68a4-452f-b8c1-f8edb4919fdb` — `COMPLETED`, `overall_score=83.92`, `6/6` evaluated in place (`gemini-3.1-flash-lite`), `levels_updated=true`.
- `28da829e-d028-4907-b792-a2e1cafa7392` — `COMPLETED`, `overall_score=84.12` (confirmed base-name validator bug for dashed titles; fixed in `217eb77`).
- `c70fdda2-89ee-4094-a0b6-eeb6118bcebc` — `COMPLETED`, `overall_score=56.92`, `current_difficulty=4`, Q4–Q6 all **`source='llm'`, `version=2`**, zero `generation_error`.

### Key Findings / Open Items for Next Session
1. **Deferred — AI-era markup & editor deprioritization (Module 5 follow-up, revisit later):**
   - `html` and `css` are currently categorized as `Language` (alongside `python`, `java`, `c++`, `sql`), while `html5`/`css3` are separate `Frontend` rows instead of versioned aliases under `html`/`css` (D7). Result: `css` (`42`) + `css3` (`30`) = `72` CSS questions, while `dbms` has `0` and `operating systems`/`fastapi`/`postgresql`/`spring boot` have `0` at L3–L4.
   - `Tool/DevOps` mixes high-signal tools (`docker`, `kubernetes`, `git`) with editors/IDEs (`vs code`, `intellij idea`).
   - Saved plan when revisited: (1) reversible migration recategorizing markup/styling as `Markup/Styling`, merging `html5→html` and `css3→css` as aliases, deactivating excess `css3` rows (reversible, no deletes); (2) add `SKILL_CATEGORY_PRIORITY` and `SEED_TARGET_BY_CATEGORY` in `backend/app/core/config.py` (high-signal → `30`, tools/cloud/testing → `10`, markup/tools/misc → `0`); (3) update `_order_candidate_skills()` and `seed_question_bank.py` with zero hardcoded skill names; (4) run targeted `--resume` seeding for `dbms`, `operating systems`, `oop`, `fastapi`, `postgresql`, `spring boot`, `react`, `computer networks`, `data structures & algorithms`, `express.js`, `go`.
2. **Module 5 — Remaining open items:**
   - First L2–L4 seeding pass completed (`182/400` calls, `1,151 → 1,736` active, `KP: 0 → 585`), but several high-signal buckets stopped early on transient errors/drops and are still under target `30`.
   - `served_at` stays `None` when the UI only uses `POST /start` + read-only `GET /state` (D9).
   - Module 5 code/migration/docs changes are currently **uncommitted** on branch `fix/phase0-safety`.
   - `intervai_test` full suite (before unique-suffix fix in `test_module5_option_c_and_levels.py`): `576` total — `432 passed, 140 failed, 1 error, 3 skipped`.
3. **Database hygiene (no destructive edits made):**
   - `intervai.interview_answers` has `33` historical duplicate `(session_id, question_id)` pairs across `166` rows (new duplicates blocked by Module 1 idempotency; take `pg_dump` backup before any dedupe + unique-index migration).
   - `intervai.relationships` has legacy non-project rows (`Experience=244`, `Achievements=34`, `Education=31`, `Certifications=19`, `Languages=9`; `Projects=1,627`).
   - Older resumes in `intervai` retain pre-Module-2 unordered `technologies` arrays until re-analyzed.
4. **Module 6 — Selective Cleanup & Final Verification (`intervai_test` only, `-m "not live"`):**
   - **Counts comparison:**
     - Original commit (`c533a7b`): `623` total (`478 passed, 142 failed, 3 skipped, 0 errors`).
     - Post-rotation feature (`e93fb96`): `634` total (`589 passed, 42 failed, 3 skipped, 0 errors`).
     - Final (`1fed182` + `PROGRESS.md`): **582 collected (`581` `-m "not live"` executed, `1` `live` deselected) — `578 passed, 3 skipped, 0 failed, 0 errors`**.
   - **Selective cleanup commits (Groups 1–4, local only):**
     - **Group 1 (`606cf7d`) — Deleted (`53` tests in Group 1 + `1` in Group 4 = `54` total deleted, all documented in `DECISIONS.md`):**
       - Deleted files (`7` files, `50` tests): `test_duplicate_question_skip_godmode.py` (7), `test_prefetch_part_c.py` (5), `test_phase1_backup_pool.py` (2), `test_simulation_10q.py` (4), `test_phase7_end_to_end.py` (8), `test_phase7_score_based_adaptation.py` (12), `test_phase7_follow_up_intelligence.py` (12).
       - Deleted individual tests (`4` tests): `test_phase11_overhaul_edge_cases.py::{test_next_question_idempotency_prevents_duplicates, test_duplicate_rejection_falls_back_to_next_eligible_topic_cleanly}` (2), `test_phase7_safety_reliability_recovery.py::test_rag_generation_failure_handled_gracefully` (1), and `test_quality_part_b.py::TestPartBBreadthQuota::test_quota_prefers_unmet_claim_when_budget_is_tight` (1, in `1fed182`).
     - **Group 2 (`2a52129`) — Rewritten (`5` tests) + Fixed validator/ended-session guards (`1` test fixed):**
       - Restored `DIFFICULTY_WORD_CAPS` / `word_count_exceeded` rejection (`PROJECT_SPEC` 4.1) in `backend/app/services/rag/validator.py` (fixes `test_phase2_difficulty_calibration.py::test_word_count_cap_enforced_by_difficulty`).
       - Enforced ended/completed/abandoned status rejection (`HTTPException(400)`) in `backend/app/services/session_service.py` & `backend/app/api/v1/endpoints/evaluation.py` (Invariants 2 & 4) while preserving duplicate-submit idempotency (D11).
       - Rewrote `5` tests for fixed 6-slot API (`O4 >= 4` evaluated / `< 4` `ABANDONED`, D10 rollback/no orphan rows, D11 idempotent start/submit/end): `test_phase7_safety_reliability_recovery.py` (4) and `test_phase11_overhaul_edge_cases.py::test_next_question_on_ended_session_raises_400` (1).
     - **Group 3 (`990a596`) — D2 widening & empty-bank-only 503 (`1` test fixed + `1` test added):**
       - Fixed `backend/app/services/adaptive_selection_service.py` (`_select_skill_question_with_widening`) & `backend/app/services/session_service.py` (`_select_question_for_skill_slot`) so skill selection widens across candidate skills and any active bank question on a non-empty bank and raises `503` ONLY when the bank has zero active questions.
       - Updated `test_difficulty_calibration_five_levels.py::test_interview_state_preservation_on_generation_failure` (empty SQLite bank fixture expects `503` while preserving Q1/A1 state) and added `test_d2_widening_succeeds_on_small_nonempty_bank_without_503`.
     - **Group 4 (`1fed182`) — Mock LLM & quota strategy cleanup (`2` tests fixed + `1` obsolete test deleted):**
       - Removed hardcoded `"FastAPI"`/`"IntervAI"` fallback in `backend/app/services/llm/fake.py` (`SDKContractFakeProvider`) and added calibrated L1/L2 outputs (`test_rag_pipeline_generates_and_persists_contract_metadata` and `test_all_five_difficulty_levels_via_rag_generation` passing).
       - Removed `TestPartBBreadthQuota::test_quota_prefers_unmet_claim_when_budget_is_tight` from `backend/tests/test_quality_part_b.py` and documented it under D4 in `DECISIONS.md`.

---

## Historical Notes (Before 2026-12-21)

## Phase 0 - Findings (Complete)
- [x] Run real count queries to verify question/skill counts
- [x] Flag level 4-5 questions that exceed 1-3 minute answer time
- [x] Record true numbers in this file

## Phase 1 - Skill Normalization and Aliases (Complete - Core Implementation)
- [x] Create skills and skill_aliases tables (migration)
- [x] Seed from skill_aliases.yaml and canonicalizer taxonomy (188 skills, 373 aliases)
- [x] Implement normalize_skill() and resolve_skill() with DB-backed lookups
- [x] Add in-memory alias index cache loaded at startup (_alias_index property)
- [x] Migrate existing questions to reference skill_id (224 questions updated)
- [x] Add skill_id FK to question_bank_questions table

## Resume Analysis Fix (Complete)
- [x] Root cause: `Skill.name` attribute used instead of `Skill.canonical_name` in entity_service.py and skills.py (schema change from old `name` column to `canonical_name`)
- [x] Fixed entity_service.py line 163: `Skill.canonical_name.ilike()` instead of `Skill.name.ilike()`
- [x] Fixed entity_service.py line 165: `Skill(canonical_name=...)` instead of `Skill(name=...)`
- [x] Fixed skills.py line 49: `link.skill.canonical_name` instead of `link.skill.name`
- [x] Fixed skill casing: skills now stored with proper taxonomy casing (e.g., "Java" not "java")
- [x] Fixed project technology extraction: technologies now properly extracted from project header lines (clean_project_title was incorrectly filtering out known skills like "Java", "Spring Boot")
- [x] All four analysis stages working: extract-entities (stage 2), extract-relationships (stage 3), projects stored with technologies and claims

## Strict Scope Enforcement (Complete)
- [x] ONLY skills/technologies (from Skills/Technical Skills section + project technologies) and projects (from Projects section) are stored
- [x] Personal info (name, location, contact), education, experience, certifications, summary, hobbies, references - NOT extracted or stored
- [x] Verified: 34 skills extracted, 1 project extracted, 0 personal info patterns found in skills/projects
- [x] Experience level NOT extracted (default starting level = 2, recorded in DECISIONS.md)
- [x] Existing privacy-gate tests still pass

## P2 - Data Model (additive) - interview_questions P2 columns (Complete)
- [x] Migration 5b69cb740ee0: added slot_type (skill|project), served_at, source (bank|baseline|llm), source_question_id, version columns to interview_questions
- [x] Unique indexes: (session_id, slot_position) and (session_id, source_question_id) partial unique index
- [x] Migrated existing QB: rows in target_project to source_question_id, cleared target_project for bank questions
- [x] Updated session creation to create InterviewQuestion records for all 6 slots at startup
- [x] Q1-Q3: skill questions from bank (READY with text), Q4-Q6: project baseline (PENDING)
- [x] Stop storing "QB:<uuid>" in target_project (migrated existing rows)
- [x] Skill questions show topic/level in UI; "Project" and "Resume-Grounded" chips only for project questions

## Phase 3 - Session Creation (skill slots Q1-Q3) (Complete)
- [x] In ONE transaction with ZERO LLM calls: resolve candidate skills, read user per-skill level (default 2), select 3 distinct skill questions
- [x] Save session, slots 1-3 (READY, non-empty text) AND slots 4-6 (baseline PENDING)
- [x] On any failure roll back and return clear error; session never exists without its 6 slots
- [x] Selection widens: ramp around user's level (base-1, base, base+1 clipped 1-5) on candidate skills -> nearest level of same skill (lower first) -> other candidate skills -> related taxonomy skills -> most common skills in bank
- [x] Exclusion: HARD within session; SOFT across sessions (prefer unseen, then least recently seen)
- [x] Log every widening step (skill, requested level, served level)

## Phase 2 - Large-Scale Question Seeding (Infrastructure Complete, Partial Generation)
- [x] Create offline seeding command (seed_question_bank.py)
- [x] Seed 100+ skills with aliases (188 skills, 373 aliases)
- [ ] Generate questions for each skill x difficulty (target 30 per bucket) - infrastructure ready, L1-L2 generated
- [x] Quality gates: dedupe, near-duplicate rejection, answerability check
- [x] Idempotent/resumable with progress logging
- [x] Coverage report output
- [x] Real DB has ~1,150 questions across 188 skills (up from 256)

## Section 4 - Adaptation Across Interviews (Complete)
- [x] 4(b) Disable per-question adaptive selection (feature flag ADAPTIVE_SELECTION_ENABLED=False, default off)
- [x] 4(b) Disable project pool tiers (feature flag PROJECT_POOL_TIERS_ENABLED=False, default off)
- [x] 4(c) Per-user, per-skill ability storage: user_skill_levels table (migration 08c804dea6ea, reversible)
- [x] 4(c) Overall level tracking: added overall_ewma_score column (migration c36c2aeb2def, reversible)
- [x] 4(d) Once-per-session update rule: EWMA (alpha=0.3), one level step max, guards for abandoned/failed eval
- [x] 4(d) Idempotent update: runs once per COMPLETED session, duplicate triggers skipped
- [x] 4(e) Session start logic: Q1-3 ramp around base level (base-1, base, base+1), Q4-6 at overall level
- [x] 4(e) Tests (13 new, all passing): first-time default, high/low score steps, outlier smoothing, idempotency, user isolation, Q1-3/Q4-6 difficulty logic
- [x] 4(e) Worked example verified: fake user level 2 -> 3 after high score (90), stays 3 after outlier (95 then 60)

## CORS Fix (Complete)
- [x] Added global exception handlers (Exception + HTTPException) ensuring CORS headers on ALL error responses
- [x] Added expose_headers=['*'] to CORSMiddleware
- [x] Frontend: show real status (network vs 4xx vs 5xx), request_id, log error details to console
- [x] Renamed "Adaptive Telemetry" panel to "Session Status", removed per-question adaptation wording
- [x] E2E tests: CORS headers on 401/404 errors and preflight requests (3 passing)

## Architecture Items Status

| Item | Status |
|------|--------|
| Skill/Pool State Machine | DONE (atomic compare-and-swap transitions) |
| Background Project-Pool Generation | DONE (ThreadPoolExecutor, 3 workers) |
| Fast Routing Evaluation | NOT NEEDED (removed per MASTER_PROMPT 4a) |
| Full Background Evaluation | DONE (separate bounded pool) |
| Bounded Q4 Wait + Fallback | DONE (~8s wait, Question Bank fallback) |
| Startup Recovery | DONE (lifespan hook, GENERATING -> PENDING) |
| Graceful Shutdown | DONE (signal handlers, pool cleanup, slot persistence) |
| Phase 2 Seeding | INFRASTRUCTURE DONE (L1-L2 generated, L3-L5 need LLM) |
| Interview-Level Adaptation | DONE (EWMA-based, per-user/skill, reversible migrations) |
| CORS Error Handling | DONE (global exception handlers, frontend error display, e2e tests) |

## Interview Start Fix (Complete)
- [x] Root cause: `selected_questions` passed as UUIDs to `_select_question_for_skill_slot` which expected Question objects; fixed by handling both UUID and Question objects in exclusion logic
- [x] Session creation now saves Q1-3 in same transaction: distinct skill questions with session_id, slot_position 1-3, slot_status READY, non-empty question_text
- [x] Fallback logic: nearest available level of same skill (lower first), then another candidate skill, then most common skills in bank; logs every fallback (skill, requested level, served level)
- [x] Q1-3 always skill-based from DB, never project questions; Q4-6 return "preparing" status while generating
- [x] Questions never repeat in a session: DB unique constraint on (session_id, question_bank_id) via target_project + code checks
- [x] Verified full 6-question flow through HTTP API: Q1-3 skill-based (python, rust, React), Q4-6 project-based (PENDING_GENERATION while background job runs)

## Architecture Items Status

| Item | Status |
|------|--------|
| Skill/Pool State Machine | DONE (atomic compare-and-swap transitions) |
| Background Project-Pool Generation | DONE (ThreadPoolExecutor, 3 workers) |
| Fast Routing Evaluation | NOT NEEDED (removed per MASTER_PROMPT 4a) |
| Full Background Evaluation | DONE (separate bounded pool) |
| Bounded Q4 Wait + Fallback | DONE (~8s wait, Question Bank fallback) |
| Startup Recovery | DONE (lifespan hook, GENERATING -> PENDING) |
| Graceful Shutdown | DONE (signal handlers, pool cleanup, slot persistence) |
| Phase 2 Seeding | INFRASTRUCTURE DONE (L1-L2 generated, L3-L5 need LLM) |
| Resume Analysis (Stage 2) | FIXED (Skill.name -> canonical_name, project tech extraction, strict scope) |
| Interview-Level Adaptation | DONE (EWMA-based, per-user/skill, reversible migrations) |
| CORS Error Handling | DONE (global exception handlers, frontend error display, e2e tests) |
| Interview Start Regression | FIXED (Q1-3 distinct skill questions, fallback logic, no repeats) |
| Strict Scope Enforcement | DONE (only skills/tech + projects stored, verified) |
| P2 Data Model (interview_questions) | DONE (slot_type, served_at, source, source_question_id, version, unique indexes) |
| P3 Session Creation | DONE (slots 1-3 READY, 4-6 baseline PENDING, zero LLM, fallback logging) |

## Testing Status (as of 2026-12-17)

**Total Tests: 605** (60 test files, exact count from collect-only)

**New Tests Added: 16** (all passing)
- test_user_skill_levels.py (13/13) ✅
- test_e2e_next_question_cors.py (3/3) ✅

**Key Test Results:**
- Section 4 (Adaptation Across Interviews): 13/13 passing
- CORS Error Handling: 3/3 passing (200/401/404/preflight)
- Phase 7 Adaptive Selection: 8/8 passing
- Resume Analysis Fix: Stage 2 extract-entities working, projects extracted with technologies
- Full interview flow verified: 6 distinct questions (Q1-3 skill-based, Q4-6 project-based)
- Strict Scope: Verified - only skills/tech + projects stored, no personal info
- P2 Data Model: Migration applied, unique indexes created, existing data migrated
- P3 Session Creation: 6 slots created at session start (Q1-3 READY, Q4-6 PENDING)

**Pre-existing Failures (124 across 14 test files):**
- LLM calls not mocked in tests
- Missing question bank data in test fixtures for some skills
- Flaky test: `test_next_question_records_usage_once_per_display` (state leakage)
- 4 tests in test_phase7_score_based_adaptation.py fail because they test the disabled per-question adaptive engine (expected - feature flag ADAPTIVE_SELECTION_ENABLED=False)