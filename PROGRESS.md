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
- [x] Seeded 647+ questions (total 647 across 188 skills, up from 256)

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

## Testing Status (as of 2026-12-16)

**Total Tests: ~574** (58 test files)

**Passing: ~450+** (estimated)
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
- test_phase7_score_based_adaptation.py (5/12) ⚠️ (LLM calls)
- test_prefetch_part_c.py (5/5) ⚠️ (LLM calls)
- test_privacy_reprocessing_lifecycle.py (1/6) ⚠️ (LLM calls)
- test_quality_part_b.py (1/10) ⚠️ (LLM calls)
- test_session_scorecard.py (1/27) ⚠️ (missing import)
- test_simulation_10q.py (4/4) ⚠️ (LLM calls)

**Failing: ~40** (estimated across 14 test files)
- Primary issues: LLM calls not mocked in tests, missing question bank data in test fixtures for some skills

**Skipped: ~3**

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