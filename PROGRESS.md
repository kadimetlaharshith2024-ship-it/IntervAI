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