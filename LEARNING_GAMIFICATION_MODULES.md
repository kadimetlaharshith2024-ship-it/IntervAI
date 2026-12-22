# IntervAI — Personalised Learning & Gamification Modular Build Plan

**Architecture Spec:** [LEARNING_GAMIFICATION_SPEC.md](LEARNING_GAMIFICATION_SPEC.md)  
**Source Brief:** [IntervAI_Personalised_Learning_Gamification_Idea.pdf](IntervAI_Personalised_Learning_Gamification_Idea.pdf)

> **Execution Discipline (Carried Forward from Modules 0–6):**
> Work **strictly one module at a time** in the order below. Every module must pass its tests on `intervai_test` (`-m "not live"`, mocked LLMs) and commit locally (never pushing secrets, logs, or dumps) before starting the next module. Never run `alembic downgrade` or destructive scripts against the live `intervai` database (`D13`).

---

## Module Dependency Roadmap

| Module | Name | Depends On | Core Deliverable |
|---|---|---|---|
| **Module L0** | Config, Schema & Reversible Migrations | Core M0–M7 stable | Tables (`user_learning_profiles`, `user_weaknesses`, `daily_learning_tasks`, `learning_task_attempts`, `exp_transactions`, `learning_daily_activity`, `user_badges`) + `config.py` settings, tested on DB copy. |
| **Module L1** | Weakness Identification & Lifecycle Engine | Module L0 | Post-evaluation hook (`COMPLETED` sessions only, idempotent) + `WeaknessService` + canonical `skill_id` resolution (`D7`). |
| **Module L2** | Sequential Learning Plan & Anti-Repeat Task Engine | Module L1 | Circular skill/gap rotation, 6 indexed task families, 3-tier duplicate prevention, plain-English `<= 35`-word validator, baseline/bank generator + hybrid plan refresh. |
| **Module L3** | Micro-Task Verification & Non-Blocking LLM CAS Upgrade | Module L2 | Fast active-check evaluator (`>= 55.0` pass), bounded retry + hint feedback, idempotent task completion + background CAS personalization. |
| **Module L4** | EXP Ledger & Timezone-Safe Streak + Protection Engine | Module L3 | Atomic `exp_transactions` ledger (`FOR UPDATE`, non-negative check), `user_timezone` + cutoff logic, `PROTECTED` missed-day EXP deduction (no topic skipping), concurrent milestone claims. |
| **Module L5** | Streak Refill, Improvement Badges & Peer Summary API | Modules L1, L3, L4 | Reversible migration for `recoverable_streak` + `POST /streak/refill`, `Weakness Conqueror` comparable-session engine, anonymized `/peers` & `/session-summary` endpoints. |
| **Module L6** | Candy-Crush Saga Roadmap UI (`/learning` Dashboard) | Modules L3, L4, L5 | Mobile-first portrait Candy-Crush Saga Map (`S-curve SVG`, bottom-to-top Day `1..20`, 1–3 gold stars / pulsing unlocked / padlock locked), peer avatar pins, Chunky Play Modal with Objectives, 3 Boosters, Mini-Leaderboard, Win/Fail preview toggle & streak refill button + scorecard link. |
| **Module L7** | Hardening, Load/Concurrency Tests & Tuning Guardrails | Module L6 | Clock-frozen midnight/DST/timezone suite, concurrent submit/milestone race tests, latency check (`<150ms` dashboard GET), token/cost accounting, doc updates. |

---

## Detailed Module Breakdown & Acceptance Gates

### Module L0 — Configuration, Data Model & Reversible Migration
- **Goal:** Establish the normalized, constraint-enforced schema and tunable settings without breaking existing `intervai` tables.
- **Tasks:**
  1. Add `LEARNING_*`, `STREAK_*`, and `EXP_*` configurable parameters to `backend/app/core/config.py` (thresholds `L-O1`..`L-O6`).
  2. Create SQLAlchemy models in `backend/app/models/learning.py` and register them in `backend/app/models/__init__.py` and `User` relationships (`cascade="all, delete-orphan"`):
     - `UserLearningProfile` (`exp_balance >= 0` check constraint)
     - `UserWeakness` (unique `(user_id, skill_id, subtopic_key)`, FK `skills.id`)
     - `DailyLearningTask` (real indexed columns `task_family`, `task_type`, `subtopic_key`, `normalized_hash`, `source_question_id`, `queue_position`, `version`, `slot_status`)
     - `LearningTaskAttempt`
     - `ExpTransaction` (unique `idempotency_key`, `balance_after >= 0` check)
     - `LearningDailyActivity` (unique `(user_id, activity_local_date)`)
     - `UserBadge` (unique `(user_id, badge_code, context_key)`)
  3. Write reversible Alembic migration adding all 7 tables + indexes + check constraints (`upgrade()` and clean `downgrade()`).
  4. Take `pg_dump` backup of `intervai`, test `upgrade -> downgrade -> upgrade` on a **copy DB (`intervai_mig_copy`)** first, then apply cleanly to `intervai_test`. Run `alembic check` (`0` drift).
- **Done when:** All constraints fail loudly on invalid writes (negative EXP, duplicate `idempotency_key`, duplicate `(user_id, activity_local_date)`, duplicate `(user_id, badge_code, context_key)`) in `intervai_test` tests, and `upgrade/downgrade/upgrade` succeeds cleanly on `intervai_mig_copy`.

---

### Module L1 — Post-Interview Weakness Identification & Lifecycle Service
- **Goal:** Automatically turn completed interview evaluations into prioritized, canonical `user_weaknesses` without duplicating rows or trusting uncompleted sessions.
- **Engineering Precautions:**
  - Strictly gated to `InterviewSession.status == "COMPLETED"` with `evaluated_count >= MIN_EVALUATED_ANSWERS` (`O3`/`O4`). Never triggered by `ABANDONED`, `IN_PROGRESS`, or `EVALUATION_FAILED`.
  - Skill lookup strictly via `resolve_skill_record()` (`D7` lowercase keys, never raw strings or hardcoded names).
  - Ignores D2-widened fallback skills when evaluating *improvement* regression/growth unless that skill was genuinely on the candidate's plan (tracked cleanly via slot provenance).
- **Tasks:**
  1. Build `backend/app/services/learning/weakness_service.py`:
     - Extract candidate gaps from `interview_answers` (`overall_score < LEARNING_WEAKNESS_THRESHOLD`, `identified_gaps`, `weaknesses`, `missing_concepts`) joined with `interview_questions`.
     - Map each question's `target_entity` (or `target_project` primary tech category if project slot) to `skills.id` + canonical lowercase `subtopic_key`.
     - Compute `severity_score` and `priority_score` using score deficit, recurring misses (`occurrence_count`), and `skills.tier == 1` priority weight.
     - Upsert `user_weaknesses` idempotently (`last_source_session_id == session.id` skip check) inside the post-evaluation completion flow.
  2. Hook into `backend/app/services/evaluation_service.py` after all answers score and `update_levels_after_interview()` finishes (`try/except` logged clearly without rolling back interview completion if learning refresh needs retry, or atomic transaction per config).
- **Done when:** Unit & integration tests prove: (a) `ABANDONED` (`< 4` answers) produces `0` weaknesses; (b) `COMPLETED` session with weak scores produces prioritized canonical weaknesses (preserving `tier=1` over `tier=2`); (c) calling weakness extraction twice for the same `session.id` does not increment `occurrence_count` or create duplicate rows.

---

### Module L2 — Sequential Plan Builder, Circular Rotation & Anti-Repeat Engine
- **Goal:** Build and refresh the ordered queue of small daily tasks (`daily_learning_tasks`) with strong anti-repetition, taxonomy eligibility, and plain-English validation.
- **Engineering Precautions (Mirroring Q1–Q6 Rotation):**
  - **No consecutive hammering:** Use circular LRU interleaving across open `user_weaknesses` (`priority_bucket`, oldest `last_practiced_at`, `skill.tier`, `skill.canonical_name`) instead of dumping 10 consecutive days of one skill.
  - **6 Indexed Task Families:** Select from eligible families based on `skills.category` (never name lists): `core_mechanism`, `practical_usage`, `edge_case_debug`, `data_schema_query`, `architecture_tradeoff`, `project_gap_repair`. No two consecutive tasks for the same `(user_id, skill_id)` may use the same `task_family`.
  - **3-Tier Duplicate Guard:** (1) `normalized_hash` & `source_question_id` uniqueness over active queue + last `30` completed tasks; (2) FastEmbed cosine similarity `< 0.80` against user's last `10` tasks for that `skill_id` (retry up to `2` times -> deterministic baseline fallback); (3) hard `<= 35`-word validator (`target 25`, `<= 2` sentences, no stacked clauses, no unstored tech claims).
  - **Hybrid Plan Refresh (`L-D7`):** Never overwrite `COMPLETED` or `ACTIVE` tasks; cancel only redundant `PENDING` tasks for topics newly marked `IMPROVED`, and insert new High-priority tasks behind head position.
- **Tasks:**
  1. Build `backend/app/services/learning/task_validator.py` (plain English word cap `35`, single-question structure check, unstored-fact guard, FastEmbed similarity vs last 10 tasks for that `(user_id, skill_id)`).
  2. Build `backend/app/services/learning/task_generator.py` (zero-LLM deterministic baseline templates per family + `QuestionBankQuestion` reuse fallback for concept checks + CAS async LLM upgrade helper).
  3. Build `backend/app/services/learning/plan_service.py` (queue builder, circular LRU interleaver, hybrid post-interview plan refresh preserving completed/active progress, ordered `queue_position` re-indexing).
  4. Run a repo grep (`backend/app/services/learning/`) confirming zero hardcoded skill, project, or tool names.
- **Done when:** Synthetic test across `10` simulated days and `3` consecutive mock interviews proves: (a) rotating skills & never back-to-back identical `task_family` for a skill; (b) `0` duplicate `normalized_hash` or cosine similarity `>= 0.80`; (c) every generated prompt passes `<= 35` words; (d) hybrid plan refresh keeps all `COMPLETED` tasks intact while removing `PENDING` tasks for resolved skills.

---

### Module L3 — Micro-Task Execution, Active Verification & Non-Blocking Upgrades
- **Goal:** Allow students to fetch Today's Task in `<150ms`, submit short explanations, receive targeted feedback, and trigger idempotent completion.
- **Engineering Precautions:**
  - `GET /learning/today` and `GET /learning/plan` are **strictly read-only** with zero LLM calls (`D8`).
  - `POST /learning/tasks/{task_id}/submit` requires `idempotency_key`: duplicate submission returns the exact saved attempt without re-evaluating or double-rewarding EXP (`D11`).
  - Bounded worker pool (`ThreadPoolExecutor`, separate from live interview project generation pool!) handles optional background CAS personalization (`source='llm'`, `version=2`) of upcoming `PENDING` tasks (`queue_position > head`).
- **Tasks:**
  1. Build `backend/app/services/learning/task_evaluator.py`:
     - Deterministic fast-path rejection for empty, single-word, copy-pasted prompt, or refusal/nonsense answers (`0 EXP`, `passed=False`, actionable hint).
     - Lightweight rubric scorer checking `expected_key_points` coverage + FastEmbed semantic match (plus optional fast mocked/LLM explanation refinement when configured), returning `score` (`0..100`), `passed = score >= LEARNING_TASK_PASS_SCORE`, `feedback`, and `missing_points`.
  2. Implement `POST /api/v1/learning/tasks/{task_id}/submit`, `GET /api/v1/learning/today`, and `GET /api/v1/learning/plan` in `backend/app/api/v1/endpoints/learning.py`.
  3. Add bounded CAS upgrade worker hook in `plan_service.py` respecting startup recovery (`GENERATING -> PENDING`).
- **Done when:** Integration tests verify: (a) `GET /learning/today` makes `0` LLM calls; (b) empty/refusal/off-topic answer fails verification cleanly with `0 EXP` and keeps task `ACTIVE`; (c) valid answer passing `>= 55.0` marks task `COMPLETED` once; (d) repeating the same `submit` request with the same `idempotency_key` returns the same response without double EXP/attempt inflation.

---

### Module L4 — Atomic EXP Ledger, Timezone-Safe Streaks & Streak Protection
- **Goal:** Implement the EXP transaction ledger, consecutive-day streak logic, and EXP-based streak protection with strict concurrency and rollback guarantees.
- **Engineering Precautions:**
  - All EXP balance changes lock `user_learning_profiles` (`SELECT ... FOR UPDATE`), append to `exp_transactions`, verify `balance_after >= 0`, and commit in one atomic transaction (`D10`).
  - Daily boundaries computed **server-side** using `user_timezone` (default `Asia/Kolkata`) + `STREAK_DAY_CUTOFF_HOUR` (`03:00` local grace cutoff).
  - Protection rule (`L-D11`): If `missed_days == 1` and `exp_balance >= STREAK_PROTECTION_COST_EXP` (`50`), deduct `50 EXP`, write `PROTECTED` row for the missed local date, preserve `streak_cycle_id`, and **keep the missed task queued at the front** (no topic skipping). Record explicit `protection_notice` for UI transparency.
  - Milestone bonus EXP (`10/25/50/75/100` consecutive days) protected by unique `(user_id, badge_code, context_key)` so neither concurrent tabs nor intentional break-and-rebuild can double-farm milestone EXP (`L-O4`).
- **Tasks:**
  1. Build `backend/app/services/learning/gamification_service.py`:
     - `credit_exp()` / `spend_exp()` with `SELECT ... FOR UPDATE` and idempotency keys.
     - `evaluate_and_apply_streak_rollover(now_utc)` handling same-day idempotency, next-day increment, 1-day missed EXP protection (when affordable & within `MAX_CONSECUTIVE_PROTECTED_DAYS`), and reset when `exp_balance < cost` or `missed_days > limit`.
     - `check_and_award_streak_milestones()`.
  2. Wire atomic completion hook inside `submit_learning_task`: completing Today's Task executes completion + EXP credit (`+25`) + streak update + milestone check in one rollback-safe DB transaction (`D10`).
  3. Add endpoints: `GET /api/v1/learning/history` (EXP ledger + daily activity + streak status + explicit protection notice) and `PATCH /api/v1/learning/preferences` (`user_timezone`, `auto_streak_protection`).
- **Done when:** Tests with injected clocks prove all Section 6–8 scenarios: (a) consecutive completions increment streak `1 -> 2 -> ...`; (b) missing 1 day with `150 EXP` deducts `50 EXP`, preserves streak, leaves `100 EXP`, and keeps the same pending task at queue front; (c) missing 1 day with `30 EXP` or `0 EXP` resets streak cleanly without going negative; (d) hitting day 10 grants `+100 EXP` and `Consistency Starter` badge exactly once even under simulated double calls; (e) simulated DB exception rolls back both task completion and EXP row (`0` orphan rows).

---

### Module L5 — Broken-Streak EXP Refill, Improvement Achievements & Peers API
- **Goal:** Support explicit manual broken-streak refill (`-50 EXP`), reward measurable technical improvement (`Weakness Conqueror`), and expose anonymized peer/milestone signifiers for the Saga Map.
- **Engineering Precautions (`L-D11`, `L-D13`, `L-D14`):**
  - Broken streak keeps the exact unfinished task queued at `queue_position = 1` when the student comes back; `recoverable_streak` + `recoverable_missed_date` allow spending `50 EXP` via `POST /api/v1/learning/streak/refill` (non-negative ledger enforced).
  - Improvement badges compare `same canonical skill_id`, `difficulty >= baseline_difficulty`, `>= 2` completed tasks, and `COMPLETED` sessions only (never `ABANDONED`).
  - Peer milestone positions (`GET /api/v1/learning/peers`) use anonymized display labels/initials (no PII emails/resumes exposed).
- **Tasks:**
  1. Add reversible Alembic migration (`f9b0c1d2e3f4`, tested on copy DB `intervai_l5_copy` first) adding `recoverable_streak` (`INTEGER DEFAULT 0`) and `recoverable_missed_date` (`DATE NULL`) on `user_learning_profiles`. Update `PlanService` default capacity to `max_queue_size = 20`, `steps_per_weakness = 3` so multi-interview weaknesses divide cleanly across consecutive Day nodes.
  2. Update `GamificationService` to snapshot `recoverable_streak` on reset and implement atomic `refill_broken_streak(user_id)`. Add `POST /api/v1/learning/streak/refill`.
  3. Build `backend/app/services/learning/achievement_service.py` (`evaluate_improvements_for_session`) hooked into `background_evaluation.py`, plus `GET /api/v1/learning/session-summary/{session_id}` & `GET /api/v1/learning/peers`.
- **Done when:** Integration tests prove broken-streak refill deducts `50 EXP` and restores streak while keeping the broken day's task queued, `Weakness Conqueror` obeys strict comparability (`L2 -> L2` passes, `L3 -> L1` or `< 2` tasks fails), and migration `upgrade -> downgrade -> upgrade` passes cleanly on a copy DB.

---

### Module L6 — Candy-Crush Saga Roadmap UI (`/learning` Dedicated Dashboard)
- **Goal:** Build a dedicated mobile-first Candy-Crush-inspired progression roadmap at `/learning` using **React + Tailwind CSS v4 + Lucide Icons** (`lucide-react` already installed; zero new packages required).
- **Engineering Precautions:**
  - Server-driven state via `GET /api/v1/learning/today`, `/plan`, `/history`, `/peers`, `POST /tasks/{id}/submit`, and `POST /streak/refill` (wrapped with `AbortController` under React `StrictMode`, zero LLM calls).
  - Double-submit guard (`idempotency_key` generated per attempt), explicit EXP refill / protection banner, and clean separation from live `/interview/:sessionId` routes.
- **Tasks:**
  1. Add `frontend/src/api/learning.js` client wrappers matching `client.js` interceptors.
  2. Build modular UI components under `frontend/src/components/learning/`:
     - `SagaMap.jsx`: Vertically scrollable centered portrait viewport (`max-w-[460px]` on desktop) with pastel candy-themed illustrated backdrop + subtle scroll parallax layers, bottom-to-top **S-curved winding SVG path** (`Day 1..20`), glowing/pulsing Current node, gold 1–3 star Completed nodes, desaturated Padlock Locked nodes (both unallocated slots and upcoming locked days), auto-scroll camera focus onto the current active Day node on initial load, and anonymized bouncing player + friend avatar pins (`Milestone` badge on milestone nodes).
     - `ChunkyLevelModal.jsx`: High-contrast rounded modal with dimmed backdrop & CSS spring pop-in animation featuring Ribbon Banner (`Day N`), Objectives icon cards, 3 toggleable Booster buttons with checkmarks, 3-row Friend Mini-Leaderboard, oversized 3D glossy green `"PLAY"` CTA button expanding the inline verification prompt/answer form, and a **Win / Fail state + demo preview toggle** (1–3 animated gold stars filling up + `"NEXT"` button vs `"Out of Moves / Needs Review"` + oversized `"RETRY"` button).
     - `GamificationDrawer.jsx`: Compact slide-over/tab drawer inside `/learning` for EXP Transaction Ledger, Streak Refill button (`-50 EXP`), Earned Badges, and Timezone / Auto-Protection settings.
  3. Add `frontend/src/pages/LearningRoadmap.jsx`, register `/learning` route in `App.jsx` & sidebar nav link in `AppLayout.jsx`, and add `"Open Learning Roadmap"` button + newly detected weaknesses / `Weakness Conqueror` highlights in `InterviewScorecard.jsx`.
- **Done when:** `npm run build` succeeds and Vitest (`@testing-library/react`) suite tests: (a) initial render focuses active node and shows Completed (stars) / Current (pulsing) / Locked (padlock) states accurately (days beyond allocated weaknesses stay locked); (b) clicking Current node opens Chunky Modal -> `"PLAY"` submits answer -> Win state animates gold stars & advances unlock to next node; (c) Fail state shows missing key points & `"RETRY"`; (d) preview toggle switches Win/Fail cleanly; (e) Streak Refill button calls `/streak/refill` and updates EXP/streak HUD.

---

### Module L7 — Hardening, Concurrency Verification & Production Readiness
- **Goal:** Verify database safety, concurrency, performance, and documentation parity before live rollout.
- **Tasks:**
  1. Write concurrency stress tests (2 parallel `submit` requests for same task, 2 tabs racing day-10 milestone) verifying zero negative balances, zero duplicate `exp_transactions`, zero duplicate `user_badges`.
  2. Write timezone & midnight rollover edge-case suite (`23:55 IST`, `01:30 IST` within `03:00` grace cutoff, `03:05 IST` next study day, UTC vs `Asia/Kolkata`).
  3. Benchmark `GET /learning/today` and `GET /learning/history` latency (`< 150ms` P95 with 100 queued tasks & 500 EXP transactions) and verify zero LLM calls on read endpoints.
  4. Verify full regression suite across BOTH interview tests and learning tests on `intervai_test` (`0` failures), check no hardcoded skill/tool strings exist under `backend/app/services/learning/`, update `DECISIONS.md` and `PROGRESS.md`, and run a clean migration dry-run on a fresh backup copy before deployment.
- **Done when:** Full `pytest -m "not live"` suite shows `0` failures/errors, latency & concurrency checks pass and are recorded in `PROGRESS.md`, and no untracked secrets/dumps exist in git.
