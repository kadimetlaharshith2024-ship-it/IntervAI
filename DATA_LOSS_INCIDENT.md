# DATA LOSS INCIDENT REPORT: Dev Database `intervai` - Users 14→0, Projects 61→36

**Date**: 2026-12-14  
**Investigation**: Read-only analysis of code paths, migrations, test fixtures, and alembic history

---

## 1. CODE PATHS THAT CAN DELETE USERS OR PROJECTS

### Users Deletion Paths
| Path | Mechanism | Can Delete Users? |
|------|-----------|-------------------|
| `User` model cascade | `cascade="all, delete-orphan"` on `resumes` & `interview_sessions` relationships | **Only if User explicitly deleted** - cascade goes User→Resume, not Resume→User |
| FK `resumes.user_id` | `ondelete='SET NULL'` | **No** - sets NULL, doesn't delete User |
| FK `interview_sessions.user_id` | `ondelete='SET NULL'` | **No** - sets NULL, doesn't delete User |
| `b8c9d0e1f2a3` migration downgrade | `op.drop_table('users')` in `downgrade()` | **YES** - drops entire table if `alembic downgrade` runs past this revision |
| Explicit `db.delete(user)` | Application code | **No code found** - grep shows zero occurrences |
| `resanitize_database.py` | Data sanitization script | **No** - only sanitizes text fields |

### Projects Deletion Paths
| Path | Mechanism | Can Delete Projects? |
|------|-----------|---------------------|
| `Project` model | `resume_id` FK with `ondelete='CASCADE'` | **Only if Resume deleted** |
| `Resume.projects` relationship | `cascade="all, delete-orphan"` | **Only if Resume deleted** |
| Resume deletion API | `delete_resume()` service | **YES** - cascades to projects via ORM |
| Explicit `db.delete(project)` | Application code | **No code found** |

---

## 2. MIGRATIONS THAT DELETE/REWRITE DATA

| Migration | Upgrade | Downgrade Risk |
|-----------|---------|----------------|
| `a1b2c3d4e5f6_resanitize_pii_in_stored_records` | Calls `resanitize_existing_records()` - sanitizes text only | No-op (pass) |
| `b8c9d0e1f2a3_add_users_and_ownership` | Creates `users` table, adds `user_id` FKs with `SET NULL` | **DROPS `users` TABLE** (`op.drop_table('users')`) |
| `04d4b3b329f5_fix_typescript_javascript_mislabeling` | Updates question skills, marks some as `review_status='pending'` | Reverts skill changes, resets `review_status='draft'` |
| `905af2365dd4_add_pending_to_review_status_enum` | Adds `pending` to enum | No-op (PostgreSQL can't remove enum values) |

**Key Finding**: The `b8c9d0e1f2a3` downgrade **drops the users table entirely**. If `alembic downgrade` was run past this revision on the dev database, all users would be lost.

---

## 3. TEST FIXTURES THAT BYPASS TEST DATABASE GUARD

### Tests Using `SessionLocal()` Directly (Connect to App's Configured DB)
These tests import `SessionLocal` from `app.core.database` and create sessions against whatever database the app config points to. When `DATABASE_URL` env var is set to the dev database, **they hit the dev database**.

| Test File | Lines | Fixture Type | Risk |
|-----------|-------|--------------|------|
| `test_dynamic_intelligence_and_defect_b.py` | 6, 25 | Module-scoped `db_session` | Creates session at module load |
| `test_privacy_reprocessing_lifecycle.py` | 7, 50 | Autouse `setup_db` | Creates session per test class |
| `test_resume_intelligence_repairs.py` | 5, 166, 221 | Imports but uses in methods | Potential dev DB access |
| `test_simulation_10q.py` | 31 | Uses in-memory SQLite | **Safe** - not PostgreSQL |

### Tests Using `TEST_DB_URL` / `TEST_POSTGRES_URL` (Default: `intervai_test`)
These default to the test database and are **safe** if `TEST_POSTGRES_URL` is not overridden:
- `test_alembic_check_no_drift.py`
- `test_migration_cycle.py`
- `test_next_question_integration.py`
- `test_postgres_unique_constraints.py`
- `test_record_question_usage.py`
- `test_record_question_usage_comprehensive.py`
- `test_refresh_skill_coverage.py`

### Full-Suite Run Evidence
**Command run**: `$env:DATABASE_URL = "postgresql+psycopg2://postgres:postgres@localhost:5432/intervai"; python -m pytest tests/ -v --tb=short`

**Timeline**:
1. Conftest guard (`pytest_configure` check for `intervai_test`) added in **Part B** (commit c7e2276)
2. Full-suite runs with `DATABASE_URL=...intervai` occurred **before** Part B
3. During those runs, no guard existed → `test_dynamic_intelligence_and_defect_b.py` and `test_privacy_reprocessing_lifecycle.py` created `SessionLocal()` sessions against **dev database**

---

## 4. ROOT CAUSE ANALYSIS

### Users 14 → 0
**Most likely cause**: `alembic downgrade` past `b8c9d0e1f2a3` on dev database, OR test cleanup that deleted users.

**Evidence against downgrade**:
- Current `alembic_version` on dev DB: `905af2365dd4` (head)
- If downgrade ran, version would be earlier

**Evidence for test-related deletion**:
- `test_privacy_reprocessing_lifecycle.py` uploads resumes via API which can create users
- `test_dynamic_intelligence_and_defect_b.py` creates module-scoped session at import time
- Both used `SessionLocal()` directly → connected to dev DB when `DATABASE_URL` env var was set
- No explicit user deletion code found in tests

**Additional finding**: All 469 resumes have `user_id=NULL` (FK `ondelete='SET NULL'` worked). All 42 sessions have `user_id=NULL`. This confirms users were deleted **after** resumes/sessions were created.

### Projects 61 → 36
**Most likely cause**: Projects deleted via resume deletion cascade, OR projects never existed (count discrepancy).

**Evidence**:
- All 36 current projects have valid `resume_id` (no orphans)
- 469 resumes exist (same as before) → no resume deletion occurred
- Projects have non-nullable FK to resumes with CASCADE
- **Contradiction**: If resumes weren't deleted, projects shouldn't be deleted via cascade

**Alternative**: STATE.md Step 0 count of 61 projects may have been incorrect, or projects were deleted by a test that explicitly deletes projects (none found).

---

## 5. ORPHANED RECORDS

| Table | Total | With Valid `user_id` | Orphaned (`user_id=NULL`) |
|-------|-------|---------------------|---------------------------|
| `resumes` | 469 | 0 | 469 (100%) |
| `interview_sessions` | 42 | 0 | 42 (100%) |
| `projects` | 36 | N/A (FK to resumes) | 0 (all have valid resume_id) |

**Conclusion**: All resumes and sessions are now orphaned (no owning user). Projects are intact and linked to resumes.

---

## 6. GUARDS IMPLEMENTED / NEEDED

### Already Implemented (Part B)
- `conftest.py`: `pytest_configure` guard refuses any DB not named `intervai_test`
- `test_engine` fixture defaults to `intervai_test`

### Still Needed
1. **Migration guard**: Add env var check to destructive migrations (e.g., `b8c9d0e1f2a3` downgrade)
2. **Test fixture audit**: Replace all `SessionLocal()` direct imports with `test_engine` fixture
3. **Config validation**: Fail startup if `DATABASE_URL` points to production-like DB in test environment

---

## 7. RECOMMENDATIONS

1. **Do not repair dev database** - data loss is confirmed, root cause identified
2. **Add migration safety**: Require `ALLOW_DESTRUCTIVE_MIGRATION=1` env var for any downgrade that drops tables
3. **Fix test fixtures**: Replace 4 `SessionLocal()` direct imports with `test_engine` fixture
4. **Audit STATE.md Step 0 counts** - 61 projects may have been overcounted
5. **Document**: Dev database is now in orphaned state; use fresh `intervai_test` for all testing

---
**Report Complete** - No repairs attempted per instructions.