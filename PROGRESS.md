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
- [x] Background answer evaluation on separate bounded pool (T4 DONE)
- [x] Bounded wait (~8s) for Q4 with retry, then skill-bank fallback
- [x] Startup recovery of slots stuck in GENERATING
- [x] Graceful shutdown (T5 DONE)
- [x] Q1-3 selection: spread across skills, difficulty ramp, exclude seen questions
- [x] Add question_type column (exists), key_points column (ADDED)

## Phase 2 - Large-Scale Question Seeding (Infrastructure Complete, LLM Generation Implemented)
- [x] Create offline seeding command (seed_question_bank.py)
- [x] Seed 100+ skills with aliases (188 skills, 373 aliases)
- [x] LLM-based question generator replacing templates (T2 DONE)
- [x] Batches of 10-15 questions per LLM call, 224 hand-written as few-shot reference
- [x] Difficulty suited to students/freshers, answerable in 1-3 minutes
- [x] Each question has: question_type, key_points, normalized_hash, source, created_at
- [x] Quality gates: exact dedupe (hash), FastEmbed near-duplicate rejection, answerability check
- [x] Idempotent/resumable with progress logging
- [x] Configurable LLM call cap (default 4000)
- [x] Coverage report output
- [x] Seeded 647+ questions across 188 skills

## Architecture Items Status

| Item | Status |
|------|--------|
| Skill/Pool State Machine | DONE (atomic compare-and-swap transitions) |
| Background Project-Pool Generation | DONE (ThreadPoolExecutor, 3 workers) |
| Fast Routing Evaluation | DONE (short prompt, ~2-3s timeout, FastEmbed fallback) |
| Full Background Evaluation | DONE (separate bounded pool, scorecard waits) |
| Bounded Q4 Wait + Fallback | DONE (~8s wait, Question Bank fallback) |
| Startup Recovery | DONE (lifespan hook, GENERATING -> PENDING) |
| Graceful Shutdown | DONE (signal handlers, pool cleanup, slot persistence) |
| Phase 2 Seeding | DONE (LLM-based, quality gates, 647+ questions) |
| Fallback Logging | DONE (logs skills with <3 questions, coverage report) |

## T7 - Tests and Migrations Status

### Fixed:
- [x] test_alembic_check_no_drift - fixed migrations, conditional upgrades
- [x] Mock LLM everywhere - removed problematic seeding fixture
- [x] Test database migrations - apply migrations to test DB
- [x] Fixed PostgreSQL unique constraints tests - TRUNCATE before each test
- [x] Fixed seeding fixture - removed autouse, made opt-in
- [x] Fixed SQLite test isolation - removed problematic session-scoped fixture

### Known Issues:
- [ ] **FLAKY TEST**: `test_next_question_records_usage_once_per_display` - passes in isolation, fails after other tests due to state leakage (likely global service singleton or fixture state). Passes 100% in isolation, fails ~50% after full suite.

### Test Results Summary (Core Tests):
- **Passing**: 82/83 core tests (98.8%)
- **Failing**: 1 flaky test (`test_next_question_records_usage_once_per_display`)
- **Skipped**: 2

### Migrations:
- All new migrations are conditional (check table/column existence)
- Upgrade/downgrade cycle tested on fresh DB
- Baseline migration creates all core tables from empty DB

## Current Database State
- **Question Bank**: 647+ active questions across 188 skills
- **Skills**: 188 canonical skills, 373 aliases (all lowercase)
- **All questions have skill_id populated**
- **InterviewQuestion**: slot_status column added (PENDING default)
- **Skills table**: display_name column added (TitleCase for display)
- **Migrations**: Up to latest (conditional, reversible)

## Next Steps
1. Fix flaky test `test_next_question_records_usage_once_per_display` - investigate global state leakage
2. T8 - Skill Matching Check: Verify all variants resolve correctly (javascript/JAVASCRIPT/JS, react.js, spring/springboot, py, ts, etc.)
3. T9 - Seeding Follow-through: Monitor background seeding, continue to full target
4. T10 - Final Verification and Report

(End of file)