# IntervAI Project Progress

## Phase 0 - Findings (Complete)
- [x] Run real count queries to verify question/skill counts
- [x] Flag level 4-5 questions that exceed 1-3 minute answer time
- [x] Record true numbers in this file

## Phase 1 - Skill Normalization and Aliases (Complete - Core Implementation)
- [x] Create skills and skill_aliases tables (migration)
- [x] Seed from skill_aliases.yaml and canonicalizer taxonomy (188 skills, 302 aliases)
- [x] Implement normalize_skill() and resolve_skill() with DB-backed lookups
- [x] Add in-memory alias index cache loaded at startup
- [x] Migrate existing questions to reference skill_id (224 questions updated)
- [x] Add skill_id FK to question_bank_questions table

## Phase 3 - Interview Flow (3 skill + 3 project) (In Progress - Core Changes Done)
- [x] Fix session creation to make ZERO LLM calls (removed execute_prefetch and ensure_backup_pool_populated)
- [x] Fix Q1-3 selection to NEVER use project questions (removed fallback logic)
- [ ] Implement slot state machine (PENDING -> GENERATING -> READY | FAILED)
- [ ] Background project question generation (slots 4-6)
- [ ] Background answer evaluation
- [ ] Bounded wait for Q4 with fallback to skill bank
- [ ] Worker pools with proper concurrency controls

## Phase 2 - Large-Scale Question Seeding (Not Started)
- [ ] Create offline seeding command
- [ ] Seed 100+ skills with aliases
- [ ] Generate questions for each skill x difficulty (target 30 per bucket)
- [ ] Quality gates: dedupe, near-duplicate rejection, answerability check
- [ ] Idempotent/resumable with progress logging
- [ ] Coverage report output

## Testing Status
- **Core tests passing**: test_interview_session.py (12/12), test_phase7_adaptive_selection.py (12/13), test_phase1_6_generation_jobs.py (5/5), test_phase6_config_startup.py (4/4), test_phase1_hard_deadline.py (2/2), test_phase1_backup_pool.py (1/2), test_phase2_target_focus_and_exhaustion.py (3/3), test_phase1_detached_claim.py (3/3), test_phase1_pregeneration.py (2/3), test_phase1_q1_race.py (1/2)
- **Tests needing updates**: Many tests still use `Skill(name=...)` instead of `Skill(canonical_name=...)`
- **Known issues**: 
  - `record_question_usage` method has bug (accessing session.skill)
  - QuestionBankService._skill_aliases attribute removed (replaced with class-level cache)
  - Skill normalization casing doesn't match test expectations (e.g., "Typescript" vs "TypeScript")
  - Many tests still use `Skill(name=...)` instead of `Skill(canonical_name=...)`

## Current Database State (Verified 2026-12-14)

### Question Bank Summary
- **Total active questions**: 224
- **Skills**: 188 (14 canonical from question bank + 174 from taxonomy)
- **Aliases**: 302
- **Questions per skill**: 32 each for 7 original skills (perfectly balanced)
- **Difficulty distribution per skill**: L1: 8, L2: 6, L3: 6, L4: 6, L5: 6
- **All 224 questions have skill_id populated**

### Skill Normalization Working
- `normalize_skill("JavaScript")` -> "Javascript"
- `normalize_skill("JAVASCRIPT")` -> "Javascript"
- `normalize_skill("javascript")` -> "Javascript"
- `normalize_skill("js")` -> "Javascript"
- `normalize_skill("react.js")` -> "React.Js"
- `normalize_skill("reactjs")` -> "React"
- `resolve_skill("JavaScript")` -> 3
- `resolve_skill("js")` -> 3
- `resolve_skill("React")` -> 10
- `resolve_skill("react.js")` -> 11 (React.Js canonical)
- `resolve_skill("UnknownSkill")` -> None

---

## PHASE 3 - NEXT STEPS (Priority Order)

1. **Fix record_question_usage bug** - The method tries to access `session.skill` but session is InterviewSession
2. **Implement slot state machine** - PENDING -> GENERATING -> READY | FAILED
3. **Implement background project question generation** (slots 4-6)
4. **Implement background answer evaluation**
5. **Implement bounded wait for Q4** with fallback to skill bank
6. **Worker pools with proper concurrency controls**

---

## STOP - Phase 3 Core Changes Complete, Test Updates Needed