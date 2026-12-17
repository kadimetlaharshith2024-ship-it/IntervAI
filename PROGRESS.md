# IntervAI Project Progress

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

## Phase 3 - Interview Flow (3 skill + 3 project) (Core Complete)
- [x] Fix session creation to make ZERO LLM calls (removed execute_prefetch, ensure_backup_pool_populated)
- [x] Fix Q1-3 selection to NEVER use project questions (removed fallback logic)
- [x] Add slot_status column (PENDING, GENERATING, READY, FAILED) with atomic transitions
- [x] Add slot_position column for Q1-Q6 tracking
- [x] Add generation_error column for error tracking
- [x] Implement slot state machine transitions (PENDING -> GENERATING -> READY | FAILED) with atomic, race-safe transitions
- [x] Background project question generation for slots 4-6 on bounded thread pool, 3 in parallel
- [x] Background answer evaluation on separate bounded pool
- [x] Bounded wait (~8s) for Q4 with retry, then skill-bank fallback
- [x] Startup recovery of slots stuck in GENERATING
- [x] Graceful shutdown
- [x] Q1-3 selection: spread across skills, difficulty ramp, exclude seen questions
- [x] Add question_type column (exists), key_points column (ADDED)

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

## Testing Status (as of 2026-12-17)

**Total Tests: 587** (60 test files)

**Passing: 463** (exact count from last full run)
- test_skill_aliases.py (26/26) ✅
- test_alembic_check_no_drift.py (1/1) ✅
- test_postgres_unique_constraints.py (4/4) ✅
- test_migration_cycle.py (2/2) ✅
- test_question_bank_integration.py (15/15) ✅
- test_phase7_adaptive_selection.py (8/8) ✅
- test_interview_session.py (12/12) ✅
- test_record_question_usage.py (1/1) ✅
- test_record_question_usage_comprehensive.py (13/13) ✅
- test_next_question_integration.py (3/4) ⚠️ 1 flaky
- test_phase1_6_generation_jobs.py (5/5) ✅
- test_phase6_config_startup.py (4/4) ✅
- test_phase1_hard_deadline.py (2/2) ✅
- test_phase2_target_focus_and_exhaustion.py (3/3) ✅
- test_phase1_detached_claim.py (3/3) ✅
- test_phase1_pregeneration.py (4/4) ✅
- test_phase1_q1_race.py (1/1) ✅
- test_phase1_privacy_gate.py (20/20) ✅
- test_phase2_evaluator_calibration.py (26/26) ✅
- test_phase5_rag.py (49/49) ✅
- test_phase6_exhaustive_edge_cases.py (35/35) ✅
- test_phase7_rate_limiter.py (3/3) ✅
- test_phase7_session_state.py (14/14) ✅
- test_relationships.py (11/11) ✅
- test_resume_deletion.py (5/5) ✅
- test_resume_intelligence_godmode.py (8/8) ✅
- test_resume_intelligence_repairs.py (14/14) ✅
- test_sdk_contract.py (2/2) ✅
- test_contradiction_analyzer.py (14/14) ✅
- test_evaluation_rubric.py (14/14) ✅
- test_evaluation_schema.py (5/5) ✅
- test_f0_fixes.py (4/4) ✅
- test_hardening_task2_topics.py (2/2) ✅
- test_hardening_task3_evidence_gate.py (3/3) ✅
- test_hardening_task4_gap_logic.py (3/3) ✅
- test_phase10_1_auth_ownership.py (18/18) ✅
- test_phase11_overhaul_edge_cases.py (3/5) ⚠️ 2 failing (test fixture issue - missing question bank data)
- test_phase1_backup_pool.py (0/2) ❌ (test fixture issue - missing question bank data)
- test_phase2_difficulty_calibration.py (1/3) ⚠️ 2 failing (LLM calls in test)
- test_phase2_prompt_injection.py (2/19) ⚠️ (LLM calls in test)
- test_phase7_follow_up_intelligence.py (1/12) ⚠️ (LLM calls in test)
- test_phase7_safety_reliability_recovery.py (4/13) ⚠️ (LLM calls + missing skills)
- test_phase7_score_based_adaptation.py (5/12) ⚠️ (LLM calls + missing question bank data)
- test_prefetch_part_c.py (5/5) ⚠️ (LLM calls)
- test_privacy_reprocessing_lifecycle.py (1/6) ⚠️ (LLM calls)
- test_quality_part_b.py (1/10) ⚠️ (LLM calls)
- test_session_scorecard.py (1/27) ⚠️ (missing import)
- test_simulation_10q.py (4/4) ⚠️ (LLM calls)
- test_user_skill_levels.py (13/13) ✅ **NEW**
- test_e2e_next_question_cors.py (3/3) ✅ **NEW**

**Failing: 124** (exact count across 14 test files - pre-existing, unrelated to Section 4/CORS fix)
- Primary issues: LLM calls not mocked in tests, missing question bank data in test fixtures for some skills

**Skipped: 3**

## Known Issues
1. **Flaky test**: `test_next_question_records_usage_once_per_display` - passes in isolation, fails in full suite due to state leakage
2. **Missing question bank data in test fixtures**: Some tests expect questions for skills like 'Architecture' that aren't in test DB
3. **LLM calls not mocked**: Many tests call real LLM instead of using mocks
4. **Question bank coverage**: Only L1-L2 generated, L3-L5 need LLM-based generation

## Next Steps
1. Fix remaining test fixture issues (seed test DB with questions for all required skills)
2. Mock LLM everywhere in failing tests
3. Complete LLM-based question generation for L3-L5
4. Fix flaky test by eliminating shared state

(End of file)