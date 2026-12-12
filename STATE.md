# STATE.md - IntervAI Backend Hardening

## STEP 0 - STATE CHECK (Completed)

### git status
- Branch: `hardening`
- Working tree: Clean (nothing to commit)

### py_compile
- `app/services/*.py`: PASSED
- `app/models/*.py`: PASSED

### Database
- Host: `::1` (localhost IPv6)
- Database: `intervai`
- Driver: psycopg2-binary

### Alembic
- Current: `9fce185e2d47`
- Heads: `9fce185e2d47` (single head)
- Current == Head: YES

### Question Bank Counts (DB vs Seed)

| Skill | DB Count | Seed Count | Diff |
|-------|----------|------------|------|
| Java | 43 | 32 | +11 |
| JavaScript | 64 | 32 | +32 |
| Python | 32 | 32 | 0 |
| React | 32 | 32 | 0 |
| Spring Boot | 32 | 32 | 0 |
| SQL | 32 | 32 | 0 |
| TypeScript | 0 | 32 | -32 |
| **Total** | **235** | **224** | **+11** |

**DB Difficulty Distribution (per skill):**
- Levels 1-5: Java (10,11,8,7,7), JavaScript (16,12,12,12,12), Python/React/Spring Boot/SQL (8,6,6,6,6 each)

**Seed Difficulty Distribution (per skill):**
- All 7 skills: Level 1: 8, Levels 2-5: 6 each (32 total per skill)

### Row Counts
- `skill_coverage`: 225
- `question_usage_history`: 0
- `candidate_question_history`: 0
- `users`: 14
- `projects`: 61

### record_question_usage
- **Definition**: `app/services/question_bank_service.py:620`
- **Call sites**:
  1. `app/services/adaptive_selection_service.py:1975` (skills phase)
  2. `app/services/adaptive_selection_service.py:2214` (project phase)
  3. `app/services/adaptive_selection_service.py:2309` (fallback generation)
  4. `app/services/adaptive_selection_service.py:1656` (prefetch consumption) - ADDED
  5. `app/services/adaptive_selection_service.py:1822` (project prefetch consumption) - ADDED
- **Test**: `tests/test_record_question_usage.py` - FAILS (fixture `db_session` not defined)
- **New comprehensive test**: `tests/test_record_question_usage_comprehensive.py` - 13 tests PASSED

### refresh_skill_coverage
- **Definition**: `app/services/question_bank_service.py:708`
- **Call sites**: NONE FOUND

### skill_aliases.yaml
- **Files**: 
  - `app/resources/skill_aliases.yaml` (primary)
  - `app/resources/skill_aliases_extended.yaml` (extended)
- **Path resolution**: `Path(__file__).parent.parent / "resources" / "skill_aliases.yaml"` in `question_bank_service.py:39` and `skill_discovery_service.py:92` (uses extended)
- **TypeScript/JavaScript**: KEPT SEPARATE in both files (distinct canonical skills)

### Duplicate Class Definitions in `app/models/question_bank.py`
| Class | Line |
|-------|------|
| QuestionBankQuestion | 9 |
| QuestionUsageHistory | 85 |
| QuestionBankImportLog | 113 |
| CandidateQuestionHistory | 130 |
| SkillCoverage | 148 |
| SkillCoverageHistory | 178 |
- **NO DUPLICATES** - each class defined exactly once

### QuestionBankSelectionRequest Call Sites
| File | Line | Parameter Used |
|------|------|----------------|
| `app/api/v1/endpoints/question_bank.py` | 59 | Receives `difficulties` (list) from API |
| `app/services/adaptive_selection_service.py` | 868 | `difficulties=[target_difficulty]` (list) |
| `app/services/adaptive_selection_service.py` | 1917 | `difficulties=[target_difficulty]` (list) |
| `app/services/question_bank_service.py` | 314 | Reads `request.difficulties` (list) |
| `app/services/session_service.py` | 178 | **FIXED: `difficulties=[initial_difficulty]` (list)** |

### Test Status
- `tests/test_record_question_usage.py`: 1 test, **ERROR** (missing `db_session` fixture)
- `tests/test_record_question_usage_comprehensive.py`: 13 tests, **ALL PASSED**
- `tests/test_skill_aliases.py`: 24 tests, **ALL PASSED**
- `tests/test_interview_session.py`: 12 tests, **ALL PASSED**
- Other test files have `db_session` fixture defined locally (in-memory SQLite)

### Discrepancies: Earlier Audits vs Actual State
1. **Question bank table name**: Earlier references may say `question_bank` but actual table is `question_bank_questions`
2. **Difficulty column**: Earlier references may say `difficulty` but actual column is `difficulty_level` (integer 1-5)
3. **TypeScript in DB**: Missing from database (0 questions) but present in seed (32 questions)
4. **Java/JavaScript counts**: DB has more questions than seed (likely manual additions)
5. **refresh_skill_coverage**: Defined but never called
6. **session_service.py**: Fixed to use `difficulties` list instead of `difficulty`

---

## STEP 1 - USAGE TRACKING (Completed)

### Changes Made
1. **Fixed `record_question_usage` idempotency** (`question_bank_service.py:620`):
   - Now checks `CandidateQuestionHistory` for `(candidate_id, question_bank_question_id, session_id)` combination
   - Properly idempotent per `(candidate, question, session)` 
   - Records to both `QuestionUsageHistory` (analytics) and `CandidateQuestionHistory` (idempotency)

2. **Added missing `record_question_usage` calls** in `adaptive_selection_service.py`:
   - Line ~1656: Prefetch consumption path
   - Line ~1822: Project prefetch consumption path

3. **Added database unique constraints** (2 migrations):
   - `48b9efa9462e`: Unique index on `question_usage_history(question_id, session_id, session_type)` and `candidate_question_history(candidate_id, question_bank_question_id, session_id)`
   - `122c17314e83`: Dropped old unique index `idx_cqh_candidate_question` on `candidate_question_history(candidate_id, question_bank_question_id)`, kept new constraint on `(candidate_id, question_bank_question_id, session_id)`

4. **Comprehensive tests** (`tests/test_record_question_usage_comprehensive.py`):
   - 13 tests covering all delivery paths (bank, backup, RAG, prefetch, project prefetch)
   - Idempotency tests (same candidate/question/session, different candidate, different session)
   - "Selection does not consume" test
   - Prefetch generation does not record usage test
   - Concurrent double-submit test
   - Transaction consistency test
   - Multiple questions same session test
   - **ALL 13 TESTS PASSED**

### Commits Made
- `f77fbc4`: STEP 1: Usage tracking - fix record_question_usage idempotency, add missing calls, add unique constraints, add comprehensive tests

---

## STEP 2 - SELECTION SCHEMA (Completed)

### Issue
- `QuestionBankSelectionRequest` schema defines `difficulties: List[int]` (list of difficulties per slot)
- `session_service.py:178` incorrectly passed `difficulty=initial_difficulty` (single int)
- All other call sites correctly use `difficulties=[...]` (list)

### Fix
- Fixed `session_service.py` to pass `difficulties=[initial_difficulty]` (list)
- The service pads the list to match `count` if fewer difficulties provided

### Tests
- All existing interview session tests pass (12 tests)
- No regression in selection logic

### Commits Made
- `9a365ae`: STEP 2: Selection schema - fix session_service.py to use difficulties list

---

## STEP 3 - SKILL ALIASES (Completed)

### Changes Made
1. **Fixed error handling** in both `QuestionBankService` and `SkillDiscoveryService`:
   - Raise `FileNotFoundError` with clear message if YAML file missing
   - Raise `yaml.YAMLError` with clear message if YAML malformed
   - Raise `ValueError` with clear message if structure invalid (missing `skill_aliases` key, wrong types)
   - No more silent fallbacks to empty aliases

2. **Updated primary `skill_aliases.yaml`** with common resume skill variations:
   - Added `Java 8`, `Java 11`, `Java 17`, `Java 21`, `core java`
   - Added `python3`, `python 3`
   - Added `NodeJS`, `nodejs` to JavaScript (removed `Node`, `node` which belong to Node.js)
   - Added plain `C` and `c` aliases for single-letter protection
   - Added plain `R` and `r` aliases for single-letter protection
   - Removed duplicate `Python` entry

3. **TypeScript/JavaScript kept distinct** (already correct, verified)

4. **Single-letter protection verified**: `c` → `C`, `c++` → `C++`, `r` → `R`, `rust` → `Rust`, `go` → `Go`

5. **Unknown skills fall through unchanged** (verified)

6. **Comprehensive tests** (`tests/test_skill_aliases.py`):
   - Path resolution from different working directories (3 tests)
   - Error handling for missing/malformed/invalid YAML (6 tests)
   - TypeScript/JavaScript distinct (2 tests)
   - Single-letter protection (3 tests)
   - Unknown skills fallback (2 tests)
   - Common resume skill aliases (8 tests: Java, Python, JavaScript, React, Spring Boot, SQL, Cloud, DevOps)
   - **ALL 24 TESTS PASSED**

### Commits Made
- `be0d8d5`: STEP 3: Skill aliases - fix path resolution, add error handling, update aliases, add tests

---

## Summary

### All Steps Completed (STEP 0-3)
- ✅ **STEP 0**: State check documented
- ✅ **STEP 1**: Usage tracking - idempotent recording on display, missing calls added, unique constraints, comprehensive tests
- ✅ **STEP 2**: Selection schema - fixed `session_service.py` to use `difficulties` list
- ✅ **STEP 3**: Skill aliases - error handling, updated aliases, comprehensive tests

### Test Results
- `tests/test_record_question_usage_comprehensive.py`: **13 passed**
- `tests/test_skill_aliases.py`: **24 passed**
- `tests/test_interview_session.py`: **12 passed**
- **Total: 49 tests passed**

### py_compile
- `app/services/*.py`: **PASSED**
- `app/models/*.py`: **PASSED**

### Commits Made
1. `f77fbc4`: STEP 1: Usage tracking
2. `9a365ae`: STEP 2: Selection schema
3. `be0d8d5`: STEP 3: Skill aliases

---

## Remaining Work (STEPS 4-7 - Not Started)
- **STEP 4**: Duplicate models - investigate and resolve any duplicate class definitions
- **STEP 5**: Skill coverage - verify and fix skill_coverage table consistency
- **STEP 6**: Bank reconciliation - reconcile question_bank_questions with seed data
- **STEP 7**: Full regression - run complete test suite

---

## Test Commands
```bash
# Run usage tracking tests
cd backend && .\venv\Scripts\python.exe -m pytest tests/test_record_question_usage_comprehensive.py -v

# Run skill aliases tests
cd backend && .\venv\Scripts\python.exe -m pytest tests/test_skill_aliases.py -v

# Run interview session tests
cd backend && .\venv\Scripts\python.exe -m pytest tests/test_interview_session.py -v

# Run all new tests
cd backend && .\venv\Scripts\python.exe -m pytest tests/test_record_question_usage_comprehensive.py tests/test_skill_aliases.py tests/test_interview_session.py -v

# Verify py_compile
cd backend && .\venv\Scripts\python.exe -c "import py_compile; import glob; [py_compile.compile(f, doraise=True) for f in glob.glob('app/services/*.py') + glob.glob('app/models/*.py')]; print('All files compiled successfully')"
```
