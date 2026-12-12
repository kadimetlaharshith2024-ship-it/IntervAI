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
- **Test**: `tests/test_record_question_usage.py` - FAILS (fixture `db_session` not defined)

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
| `app/services/session_service.py` | 178 | **BUG: `difficulty=initial_difficulty` (single int, NOT list)** |

### Test Status
- `tests/test_record_question_usage.py`: 1 test, **ERROR** (missing `db_session` fixture)
- Other test files have `db_session` fixture defined locally (in-memory SQLite)

### Discrepancies: Earlier Audits vs Actual State
1. **Question bank table name**: Earlier references may say `question_bank` but actual table is `question_bank_questions`
2. **Difficulty column**: Earlier references may say `difficulty` but actual column is `difficulty_level` (integer 1-5)
3. **TypeScript in DB**: Missing from database (0 questions) but present in seed (32 questions)
4. **Java/JavaScript counts**: DB has more questions than seed (likely manual additions)
5. **refresh_skill_coverage**: Defined but never called
6. **session_service.py**: Uses wrong parameter name `difficulty` instead of `difficulties`

---

## Next Steps
- **STEP 1**: Usage Tracking - Fix record_question_usage to only record on display, add idempotency, tests
- **STEP 2**: Selection Schema - Fix session_service.py to use `difficulties` list, align all callers
- **STEP 3**: Skill Aliases - Fix path resolution, ensure TypeScript/JavaScript distinct, add missing tech aliases

---

## Commits Made
- None yet (STEP 0 is read-only)

---

## Test Commands
```bash
# Run usage tracking test (currently fails)
cd backend && .\venv\Scripts\python.exe -m pytest tests/test_record_question_usage.py -v

# Run all tests
cd backend && .\venv\Scripts\python.exe -m pytest -x -q
```
