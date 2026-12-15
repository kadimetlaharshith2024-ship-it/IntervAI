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
- [ ] Generate questions for each skill x difficulty (target 30 per bucket) - infrastructure ready, partial generation (L1-L2)
- [x] Quality gates: dedupe, near-duplicate rejection, answerability check
- [x] Idempotent/resumable with progress logging
- [x] Coverage report output
- [x] Seeded 647 questions (total 647 across 188 skills, up from 256)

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
| Phase 2 Seeding | INFRASTRUCTURE DONE (L1-L2 generated, L3-L5 need LLM) |

## Testing Status (as of 2026-12-15)

**Total Tests: 590** (58 test files)

**Passing: 541**
- test_skill_aliases.py (26/26) ✅
- test_alembic_check_no_drift.py (1/1) ✅
- test_postgres_unique_constraints.py (4/4) ✅
- test_migration_cycle.py (2/2) ✅
- test_question_bank_integration.py (15/15) ✅
- test_phase7_adaptive_selection.py (8/8) ✅
- test_interview_session.py (12/12) ✅
- test_record_question_usage.py (1/1) ✅
- test_record_question_usage_comprehensive.py (13/13) ✅
- test_next_question_integration.py (3/3) ✅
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
- test_evaluation_service.py (39/39) ✅
- test_f0_fixes.py (4/4) ✅
- test_hardening_task2_topics.py (2/2) ✅
- test_hardening_task3_evidence_gate.py (3/3) ✅
- test_hardening_task4_gap_logic.py (3/3) ✅
- test_phase10_1_auth_ownership.py (18/18) ✅
- test_phase11_overhaul_edge_cases.py (3/5) ⚠️
- test_phase1_backup_pool.py (0/2) ❌

**Failing: 45** (across 14 test files)
- test_difficulty_calibration_five_levels.py (3/15) - RAG generation needs LLM mock, interview state preservation
- test_duplicate_question_skip_godmode.py (6/7) - question bank missing skills in test DB
- test_hardening_task1_pii.py (1/4) - missing scripts module
- test_hardening_task5_latency.py (2/3) - LLM calls in tests
- test_phase11_overhaul_edge_cases.py (2/5) - question bank / adaptive logic
- test_phase1_backup_pool.py (0/2) - question bank / backup pool logic
- test_phase2_difficulty_calibration.py (1/3) - LLM calls
- test_phase2_prompt_injection.py (2/19) - LLM calls
- test_phase7_end_to_end.py (4/8) - LLM calls / adaptive logic
- test_phase7_follow_up_intelligence.py (1/12) - LLM calls
- test_phase7_safety_reliability_recovery.py (4/13) - LLM calls / missing skills in test DB
- test_phase7_score_based_adaptation.py (4/12) - LLM calls
- test_prefetch_part_c.py (5/5) - LLM calls
- test_privacy_reprocessing_lifecycle.py (1/6) - LLM calls
- test_quality_part_b.py (1/10) - LLM calls
- test_session_scorecard.py (1/27) - missing import
- test_simulation_10q.py (4/4) - LLM calls

**Skipped: 3**

## Current Database State (Development DB: intervai)
- **Question Bank**: 647 active questions across 188 skills
- **Skills**: 188 canonical skills, 373 aliases (all lowercase)
- **All 647 questions have skill_id populated**
- **InterviewQuestion**: slot_status column added (PENDING default)
- **Skills table**: display_name column added (TitleCase for display)
- **Migrations**: Up to a60f4114f468 (head)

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

## Test Skills Question Coverage (Development DB)
| Skill | L1 | L2 | L3 | L4 | L5 |
|-------|----|----|----|----|----|
| python | 3 | 16 | 0 | 0 | 0 |
| fastapi | 2 | 8 | 0 | 0 | 0 |
| postgresql | 2 | 18 | 0 | 0 | 0 |
| docker | 2 | 8 | 0 | 0 | 0 |
| redis | 2 | 8 | 0 | 0 | 0 |
| r-tree indexing | 2 | 24 | 0 | 0 | 0 |

**Note**: Test DB (intervai_test) lacks question bank data - needs seeding fixture.

## Next Steps (Priority Order - per MASTER_PROMPT)
1. **T1 BASELINE** - DONE (recorded exact counts above)
2. **T2 QUESTION GENERATOR + START SEEDING EARLY** - IN PROGRESS
3. **T3 ADAPTIVE ENGINE** - fast routing evaluation and adaptive next-question selection
4. **T4 FULL BACKGROUND EVALUATION** - on separate bounded pool
5. **T5 GRACEFUL SHUTDOWN** - stop accepting new work, let in-flight tasks finish
6. **T6 FALLBACK LOGGING** - when skill has <3 usable bank questions
7. **T7 TESTS AND MIGRATIONS** - mock LLM everywhere, fix all failing tests
8. **T8 SKILL MATCHING CHECK** - verify all variants resolve correctly
9. **T9 SEEDING FOLLOW-THROUGH** - monitor background seeding
10. **T10 FINAL VERIFICATION AND REPORT**

(End of file)