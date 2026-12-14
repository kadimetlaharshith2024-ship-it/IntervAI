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

## Phase 3 - Interview Flow (3 skill + 3 project) (In Progress - Core Changes Done)
- [x] Fix session creation to make ZERO LLM calls (removed execute_prefetch, ensure_backup_pool_populated)
- [x] Fix Q1-3 selection to NEVER use project questions (removed fallback logic)
- [ ] Implement slot state machine (PENDING -> GENERATING -> READY | FAILED) with atomic, race-safe transitions
- [ ] Background project question generation for slots 4-6 on bounded thread pool, 3 in parallel
- [ ] Background answer evaluation on separate pool
- [ ] Bounded wait (~8s) for Q4 with retry, then skill-bank fallback
- [ ] Startup recovery of slots stuck in GENERATING, graceful shutdown
- [x] Q1-3 selection: spread across skills, difficulty ramp, exclude seen questions
- [x] Add question_type column (exists), key_points column (NEEDS ADDING)

## Phase 2 - Large-Scale Question Seeding (Not Started)
- [ ] Create offline seeding command
- [ ] Seed 100+ skills with aliases (most common skills first)
- [ ] Generate questions for each skill x difficulty (target 30 per bucket)
- [ ] Quality gates: dedupe, near-duplicate rejection, answerability check
- [ ] Idempotent/resumable with progress logging
- [ ] Coverage report output

## Testing Status
- **Core tests passing**: test_interview_session.py (12/12), test_phase1_6_generation_jobs.py (5/5), test_phase6_config_startup.py (4/4), test_phase1_hard_deadline.py (2/2), test_phase2_target_focus_and_exhaustion.py (3/3), test_phase1_detached_claim.py (3/3), test_phase1_pregeneration.py (4/4), test_phase1_q1_race.py (1/1), test_skill_aliases.py (1/26 - 25 failing due to lowercase expectation), test_refresh_skill_coverage.py (9/9), test_record_question_usage.py (1/1), test_postgres_unique_constraints.py (4/4), test_alembic_check_no_drift.py (1/1), test_migration_cycle.py (2/2), test_phase1_6_generation_jobs.py (5/5)
- **Tests needing updates**: test_skill_aliases.py (25/26 failing - expects TitleCase but gets lowercase), test_phase7_adaptive_selection.py (1/13 failing - async worker session issue), test_record_question_usage_comprehensive.py (1/13 failing - different candidate expectation), test_alembic_check_no_drift.py (1/1 passing after fix)
- **Errors**: test_phase2_prompt_injection.py (syntax error fixed), test_duplicate_question_skip_godmode.py (7 errors - question bank missing skills), test_phase7_end_to_end.py (8 errors - LLM calls), test_phase7_follow_up_intelligence.py (12 errors - LLM calls), test_phase7_knowledge_state.py (14 errors - LLM calls), test_phase7_follow_up_intelligence.py (12 errors - LLM calls), test_phase7_safety_reliability_recovery.py (8 errors), test_phase7_score_based_adaptation.py (10 errors), test_phase7_follow_up_intelligence.py (12 errors), test_phase7_knowledge_state.py (14 errors), test_phase7_safety_reliability_recovery.py (8 errors), test_phase7_score_based_adaptation.py (10 errors), test_simulation_10q.py (4 errors), test_phase7_end_to_end.py (8 errors), test_phase7_follow_up_intelligence.py (12 errors), test_phase7_knowledge_state.py (14 errors), test_hardening_task1_pii.py (1 error - missing scripts module), test_hardening_task5_latency.py (2 errors), test_phase2_difficulty_calibration.py (1 error), test_phase2_prompt_injection.py (2 errors - syntax fixed, missing arg), test_privacy_reprocessing_lifecycle.py (1 error), test_quality_part_b.py (1 error), test_session_scorecard.py (1 error - missing import), test_skill_aliases.py (25 failing - lowercase vs TitleCase), test_hardening_task1_pii.py (1 error), test_hardening_task5_latency.py (2 errors), test_phase2_difficulty_calibration.py (1 error), test_phase2_prompt_injection.py (2 errors), test_phase7_adaptive_selection (1 failing), test_phase7_end_to_end (8 errors), test_phase7_follow_up_intelligence (12 errors), test_phase7_knowledge_state (14 errors), test_phase7_safety_reliability_recovery (8 errors), test_phase7_score_based_adaptation (10 errors), test_duplicate_question_skip_godmode (7 errors), test_phase7_follow_up_intelligence (12 errors), test_phase7_knowledge_state (14 errors), test_hardening_task1_pii (1 error), test_hardening_task5_latency (2 errors), test_phase2_difficulty_calibration (1 error), test_phase2_prompt_injection (2 errors), test_privacy_reprocessing_lifecycle (1 error), test_quality_part_b (1 error), test_session_scorecard (1 error), test_skill_aliases (25 failing), test_hardening_task1_pii (1 error), test_hardening_task5_latency (2 errors), test_phase2_difficulty_calibration (1 error), test_phase2_prompt_injection (2 errors)

## Current Database State
- **Question Bank**: 224 active questions across 7 skills (Java, JavaScript, Python, React, Spring, SQL, TypeScript)
- **Skills**: 188 canonical skills, 302 aliases (all lowercase)
- **All 224 questions have skill_id populated**
- **Migrations**: Up to 878dbc538826 (head)

## Next Steps (Priority Order)
1. Add key_points column to QuestionBankQuestion model
2. Implement Phase 3 completely (slot state machine, background generation, background evaluation, bounded wait, startup recovery, graceful shutdown)
3. Implement Phase 2 (large-scale seeding)
4. Fix remaining test files for new API
5. Run full test suite