# IntervAI Project Progress

## Phase 0 - Findings (Complete)
- [x] Run real count queries to verify question/skill counts
- [x] Flag level 4-5 questions that exceed 1-3 minute answer time
- [x] Record true numbers in this file

## Phase 1 - Skill Normalization and Aliases (Complete - Core Implementation)
- [x] Create skills and skill_aliases tables (migration)
- [x] Seed from skill_aliases.yaml and canonicalizer taxonomy (188 skills, 302 aliases)
- [x] Implement normalize_skill() and resolve_skill() with DB-backed lookups
- [x] Add in-memory alias index cache loaded at startup (_alias_index property)
- [x] Migrate existing questions to reference skill_id (224 questions updated)
- [x] Add skill_id FK to question_bank_questions table

## Phase 3 - Interview Flow (3 skill + 3 project) (In Progress - Core Changes Done, State Machine Added)
- [x] Fix session creation to make ZERO LLM calls (removed execute_prefetch, ensure_backup_pool_populated)
- [x] Fix Q1-3 selection to NEVER use project questions (removed fallback logic)
- [x] Add slot_status column (PENDING, GENERATING, READY, FAILED) with atomic transitions
- [x] Add slot_position column for Q1-Q6 tracking
- [x] Add generation_error column for error tracking
- [x] Implement slot state machine transitions (PENDING -> GENERATING -> READY | FAILED) with atomic, race-safe transitions
- [x] Background project question generation for slots 4-6 on bounded thread pool, 3 in parallel
- [ ] Background answer evaluation on separate pool
- [x] Bounded wait (~8s) for Q4 with retry, then skill-bank fallback
- [x] Startup recovery of slots stuck in GENERATING
- [ ] Graceful shutdown
- [x] Q1-3 selection: spread across skills, difficulty ramp, exclude seen questions
- [x] Add question_type column (exists), key_points column (ADDED)

## Phase 2 - Large-Scale Question Seeding (Infrastructure Complete, Quality Improvement Needed)
- [x] Create offline seeding command (seed_question_bank.py)
- [x] Seed 100+ skills with aliases (188 skills, 373 aliases)
- [ ] Generate questions for each skill x difficulty (target 30 per bucket) - infrastructure ready, quality needs improvement
- [x] Quality gates: dedupe, near-duplicate rejection, answerability check
- [x] Idempotent/resumable with progress logging
- [x] Coverage report output
- [x] Seeded 256 questions (total 256 across 188 skills)

## Architecture Items Status

| Item | Status |
|------|--------|
| Skill/Pool State Machine | DONE (atomic compare-and-swap transitions) |
| Background Project-Pool Generation | DONE (ThreadPoolExecutor, 3 workers) |
| Fast Routing Evaluation | NOT STARTED |
| Full Background Evaluation | NOT STARTED |
| Bounded Q4 Wait + Fallback | DONE (~8s wait, Question Bank fallback) |
| Startup Recovery | DONE (lifespan hook, GENERATING -> PENDING) |
| Graceful Shutdown | NOT STARTED |
| Phase 2 Seeding | INFRASTRUCTURE DONE (quality improvement needed) |

## Testing Status (as of 2026-12-15)

**Total Tests: 574**

**Passing: ~546**
- test_interview_session.py (12/12) ✅
- test_phase1_6_generation_jobs.py (5/5) ✅
- test_phase6_config_startup.py (4/4) ✅
- test_phase1_hard_deadline.py (2/2) ✅
- test_phase2_target_focus_and_exhaustion.py (3/3) ✅
- test_phase1_detached_claim.py (3/3) ✅
- test_phase1_pregeneration.py (4/4) ✅
- test_phase1_q1_race.py (1/1) ✅
- test_refresh_skill_coverage.py (9/9) ✅
- test_record_question_usage.py (1/1) ✅
- test_postgres_unique_constraints.py (4/4) ✅
- test_alembic_check_no_drift.py (0/1) ❌
- test_migration_cycle.py (2/2) ✅
- test_phase7_adaptive_selection.py (8/8) ✅
- test_skill_aliases.py (26/26) ✅
- test_record_question_usage_comprehensive.py (13/13) ✅
- test_contradiction_analyzer.py (14/14) ✅
- test_evaluation_rubric.py (14/14) ✅
- test_evaluation_schema.py (5/5) ✅
- test_evaluation_service.py (39/39) ✅
- test_f0_fixes.py (4/4) ✅
- test_hardening_task2_topics.py (2/2) ✅
- test_hardening_task3_evidence_gate.py (3/3) ✅
- test_hardening_task4_gap_logic.py (3/3) ✅
- test_next_question_integration.py (3/3) ✅
- test_phase10_1_auth_ownership.py (18/18) ✅
- test_phase11_overhaul_edge_cases.py (5/5) ✅
- test_phase1_backup_pool.py (2/2) ✅
- test_phase1_privacy_gate.py (20/20) ✅
- test_phase2_evaluator_calibration.py (26/26) ✅
- test_phase5_rag.py (49/49) ✅
- test_phase6_exhaustive_edge_cases.py (35/35) ✅
- test_phase7_rate_limiter.py (3/3) ✅
- test_phase7_session_state.py (14/14) ✅
- test_postgres_unique_constraints.py (4/4) ✅
- test_relationships.py (11/11) ✅
- test_resume_deletion.py (5/5) ✅
- test_resume_intelligence_godmode.py (8/8) ✅
- test_resume_intelligence_repairs.py (14/14) ✅
- test_sdk_contract.py (2/2) ✅
- test_question_bank_integration.py (15/15) ✅

**Failing: ~28**
- test_alembic_check_no_drift.py (1) - alembic drift detection
- test_difficulty_calibration_five_levels.py (2) - LLM calls in tests
- test_duplicate_question_skip_godmode.py (4) - question bank missing skills
- test_hardening_task1_pii.py (1) - missing scripts module
- test_hardening_task5_latency.py (2) - LLM calls in tests
- test_phase2_difficulty_calibration.py (1) - LLM calls
- test_phase2_prompt_injection.py (2) - LLM calls
- test_phase7_follow_up_intelligence.py (1) - LLM calls
- test_phase7_safety_reliability_recovery.py (1) - LLM calls
- test_phase7_score_based_adaptation.py (3) - LLM calls
- test_prefetch_part_c.py (1) - LLM calls
- test_privacy_reprocessing_lifecycle.py (1) - LLM calls
- test_quality_part_b.py (1) - LLM calls
- test_session_scorecard.py (1) - missing import
- test_simulation_10q.py (4) - LLM calls

**Skipped: ~3**

## Current Database State
- **Question Bank**: 256 active questions across 188 skills
- **Skills**: 188 canonical skills, 373 aliases (all lowercase)
- **All 256 questions have skill_id populated**
- **InterviewQuestion**: slot_status column added (PENDING default)
- **Migrations**: Up to d510b98c38cc (head)

## Question Bank Service Fixes Applied
- [x] Fixed Skill(name=...) -> Skill(canonical_name=...) in all test files
- [x] Fixed question_bank_service to NOT load from production DB at import time
- [x] Made cache load lazily from YAML (no DB required for tests)
- [x] Fixed fallback alias loading to raise proper exceptions
- [x] Fixed normalize_skill to return TitleCase canonical names from YAML
- [x] Fixed test_skill_aliases.py expectations to match YAML canonical names
- [x] All 26 skill_aliases tests passing
- [x] All 8 phase7_adaptive_selection tests passing
- [x] Added 15 integration tests for question-bank service (selection, adaptive difficulty, exclusion, Q1-3 never project)

## Canonical Skill Matching Verified
- javascript/JAVASCRIPT/JavaScript/JAvaScript/js → JavaScript ✅
- react.js → React ✅
- spring/spring boot/springboot → Spring ✅
- python/py → Python ✅
- typescript/ts → TypeScript ✅

## Next Steps (Priority Order)
1. Background answer evaluation on separate pool
2. Graceful shutdown handling
3. Improve Phase 2 question generation quality (reach 30 per skill/difficulty)
4. Fix remaining test failures (mostly LLM call issues in phase7 tests)
5. Run full test suite and update FINAL_REPORT.md

(End of file)