# IntervAI — Personalised Learning & Gamification System Specification

**Status:** Proposed Product & Engineering Architecture (Post-Module 7 / V2)  
**Source Brief:** [IntervAI_Personalised_Learning_Gamification_Idea.pdf](IntervAI_Personalised_Learning_Gamification_Idea.pdf)  
**Module Execution Plan:** [LEARNING_GAMIFICATION_MODULES.md](LEARNING_GAMIFICATION_MODULES.md)  
**Applies Existing IntervAI Guarantees:** `D1`–`D16`, `O1`–`O10`, Invariants `1`–`15`, and Module 0–6 engineering safeguards (see [DECISIONS.md](DECISIONS.md) and [PROGRESS.md](PROGRESS.md)).

---

## 1. Core Design Philosophy

IntervAI must extend completed mock interviews into a **3–5 minute daily improvement loop** without turning into a click-to-farm checklist or breaking the deterministic, low-latency guarantees of the interview engine:

1. **Verifiable micro-learning over passive clicks:** Completing a daily task requires passing a short active check (2–3 sentence explanation or targeted diagnostic scenario validated against `key_points`), never a passive login or checkbox click.
2. **Non-blocking, zero-LLM screen loads:** Opening the learning plan or today's task makes **zero synchronous LLM calls**. Baseline tasks are always ready immediately from verified templates/bank items; any LLM personalization runs offline or via bounded background Compare-And-Swap (CAS) upgrades (`PENDING -> GENERATING -> READY | FAILED`).
3. **Canonical, no-hardcoding taxonomy:** Every weakness, task, and improvement badge maps to `skills.id` (`skills.canonical_name` lowercase key + `skills.tier` + `skills.category`). Zero hardcoded skill, framework, or tool names in production code.
4. **Anti-repetition across days and interviews:** Micro-tasks rotate across skills, sub-topics, and structured task families using indexed LRU columns, hard hash/ID exclusions, and FastEmbed semantic similarity checks.
5. **Auditable economy & concurrency safety:** EXP is an append-only transaction ledger with non-negative balances, idempotent completion/milestone keys, and database transactions that roll back cleanly on failure.

---

## 2. Engineering Decisions (`L-D1` to `L-D16`)

### L-D1: Micro-Task Format & Verification (Not Passive Checkboxes, Not Full Interviews)
- **Decision:** Every daily task (`daily_learning_tasks`) is a structured **3–5 minute micro-task** consisting of:
  1. Concise explanation + 2–4 `key_points` targeting the candidate's specific gap (max 2 short plain-English paragraphs), and
  2. **1 active verification prompt** (targeted micro-question / mini-scenario, hard max **35 words**, plain neutral English).
- **Completion rule:** Marked `COMPLETED` only when the candidate submits an answer that passes a fast non-refusal + key-point/semantic relevance threshold (minimum rubric/similarity gate, configurable `LEARNING_TASK_PASS_SCORE = 55.0`). Failing an attempt gives immediate hint feedback and allows a retry without awarding EXP for empty/nonsense input.
- **Why:** Prevents 5-second EXP farming while staying light enough to satisfy *Atomic Habits*.

### L-D2: Weakness Extraction Source of Truth & Session Eligibility (`O3`, `O4`, `D5`)
- **Decision:** Weaknesses are extracted **only** after an interview finishes full post-interview evaluation (`status == "COMPLETED"` with `evaluated_answers >= MIN_EVALUATED_ANSWERS`, default `4`). `ABANDONED` or `EVALUATION_FAILED` sessions **never** create, overwrite, or resolve weaknesses.
- **Inputs used from existing tables:**
  - `interview_answers`: `overall_score`, `dimension_scores`, `identified_gaps`, `weaknesses`, `missing_concepts`.
  - `interview_questions`: `slot_position`, `slot_type`, `target_entity` (resolved via `resolve_skill_record()` to `skill_id`), `target_project`, `question_family`, `difficulty`.
  - `user_skill_levels`: current per-skill `level`, `ewma_score`.
- **Idempotency:** Triggered once per `source_session_id` (unique `(user_id, skill_id, source_session_id)` snapshot or idempotent refresh guard) so scoring retries or duplicate completion events never create duplicate weakness rows.

### L-D3: Lowercase Canonical Skill Mapping & Tier Priority (`D7`, No Hardcoding)
- **Decision:** All weakness profiles (`user_weaknesses`) and daily tasks (`daily_learning_tasks`) store `skill_id` (FK to `skills.id`) alongside normalized lowercase `subtopic_key`.
- **Tiering rule:** Uses `skills.tier` and `skills.category` from DB:
  - `tier = 1` (core engineering, databases, backend/frontend frameworks, CS fundamentals) outranks `tier = 2` (hosting, IDEs, markup/styling, VCS tooling) when computing weakness priority unless `tier = 2` has no higher-tier competitors.
- **Why:** Mirrors interview skill rotation; prevents cosmetic/markup gaps from crowding out core engineering weaknesses.

### L-D4: Weakness Severity, Priority & Lifecycle State Machine
- **Decision:** Persist one active tracking record per `(user_id, skill_id, subtopic_key)` in `user_weaknesses` with strict status states:
  `OPEN` → `IN_PROGRESS` → `READY_FOR_REASSESSMENT` → `IMPROVED` (or back to `OPEN` on regression).
- **Priority formula (configurable weights):** Combines normalized score deficit (`100 - score`), recurring miss count across sessions (`occurrence_count`), `skills.tier == 1` boost, and recency.
- **Why:** Separates long-term weakness state from individual interview rows so multi-day task plans know what is still open vs resolved.

### L-D5: Anti-Repetition & Circular LRU Rotation Across Weaknesses & Task Families
- **Decision:** Prevent "7 straight days of the exact same React/Java prompt" using three interlocking guards matching Q1–Q6 interviews:
  1. **Skill/Topic Circular Interleaving:** Pending queue rotates across open `user_weaknesses` ordered by `(priority_bucket, oldest_practiced_at, skill_tier, skill_id)` rather than exhausting 10 days on one skill before touching the next. Within a complex gap, sequential **learning steps** stay ordered (`step_1_concept` -> `step_2_application` -> `step_3_scenario_debug`).
  2. **Indexed Task Family & Subtopic Rotation:** Store `task_family`, `subtopic_key`, `source_question_id`, and `normalized_hash` as **real indexed columns** on `daily_learning_tasks`. Two consecutive tasks for the same `(user_id, skill_id)` must not repeat the same `task_family`.
     - **6 Core Learning Task Families (eligibility driven by `skills.category`):**
       - `core_mechanism` (conceptual mental model & key points — level-1/2 entry step)
       - `practical_usage` (standard workflow / API / data structure use)
       - `edge_case_debug` (bugs, failure handling, boundary conditions)
       - `data_schema_query` (eligible only when `category` is Database/Data)
       - `architecture_tradeoff` (performance, scale, comparison; higher mastery step)
       - `project_gap_repair` (links back to user's `target_project` without inventing unstored stack facts)
  3. **3-Tier Duplicate Protection:**
     - *Hard exclusion:* Never reuse the same `normalized_hash` or `source_question_id` within an active queue or last `LEARNING_DEDUPE_LOOKBACK_TASKS = 30` completed tasks for that user.
     - *Semantic check:* Compute FastEmbed cosine similarity against the user's **last 10 completed/assigned tasks for that `skill_id`**; reject `>= 0.80` (retry LLM up to 2 times, else fall back to deterministic template).
     - *Plain English validator:* Prompts must pass deterministic checks: `<= 35` words (`target 25`), `<= 2` sentences, no stacked multi-part questions, no unstored tech claims.

### L-D6: Ordered Day-Node Queue (15–20 Roadmap Nodes, Locked Until Allocated)
- **Decision:** Store `queue_position` (integer `1..N`, default capacity `LEARNING_SAGA_MAP_MAX_NODES = 20`, dividing multi-interview weaknesses cleanly into `2–3` progressive sub-tasks each) instead of pre-binding `Day 1..Day N` to fixed calendar timestamps.
- **Locking Rules (`Day 1` bottom -> `Day 15–20` top):**
  - **Completed (`COMPLETED`):** Unlocked, glossy bright node displaying **1 to 3 gold stars** computed from score (`55–69 -> 1 star`, `70–84 -> 2 stars`, `85+ -> 3 stars`).
  - **Current / Unlocked (`ACTIVE` or head `PENDING` task):** Larger glowing/pulsing node with active ring & bouncing user avatar pin (only `1` current unlocked active task at a time).
  - **Locked Allocated (`PENDING` after head):** Shows padlock icon and upcoming skill preview badge; unlocks sequentially as soon as the previous Day node is passed.
  - **Locked Unallocated (slots beyond allocated weakness tasks):** Desaturated node with padlock icon (`"Complete an interview to allocate weaknesses and unlock"`).
- **Why:** If a student misses Day 2 and returns on Day 4, the broken day's unfinished task remains allocated at Today's current active node without dead calendar slots or losing progress.

### L-D7: Hybrid Plan Refresh Without Losing Progress
- **Decision:** When a `COMPLETED` interview triggers a plan refresh inside a single DB transaction (`D10`):
  1. **Preserve** all `COMPLETED` tasks and any currently `ACTIVE` (partially attempted) task untouched.
  2. Mark weaknesses whose newly evaluated `skill_id` score `>= LEARNING_IMPROVED_SCORE` (default `75.0`) as `IMPROVED`, and archive/cancel their future `PENDING` tasks (never delete completed history).
  3. Insert newly detected High-severity tasks directly behind the active head slot, renumbering remaining `PENDING` `queue_position` values deterministically.

### L-D8: Zero-Wait Baseline Tasks + Optional Async CAS Upgrade (`D8`, `D9`)
- **Decision:** Plan generation during post-interview evaluation creates deterministic baseline tasks immediately from verified templates + gap `key_points` + `QuestionBankQuestion` fallbacks (`source = "baseline"` or `"bank"`, `version = 1`, `slot_status = "READY"`).
- **Optional Upgrade:** A bounded worker pool may upgrade `PENDING` future tasks (`queue_position > head`) to personalized LLM variants (`source = "llm"`, `version = 2`) using atomic compare-and-swap (`UPDATE ... WHERE id = :id AND version = :v`). The student never waits on an LLM call to view or start today's task.

### L-D9: Append-Only EXP Ledger (`SELECT ... FOR UPDATE`, Non-Negative Check)
- **Decision:** EXP balances are governed by an immutable `exp_transactions` ledger table plus cached balance in `user_learning_profiles` (`CHECK (exp_balance >= 0)`).
- **Rules:**
  - Every credit or debit inserts a signed `delta_exp` row (`TASK_COMPLETION`, `STREAK_MILESTONE`, `IMPROVEMENT_BADGE`, `STREAK_PROTECTION_SPEND`) with `balance_after` and a unique `idempotency_key`.
  - Spending EXP locks the profile row with `SELECT ... FOR UPDATE`, verifies `exp_balance >= cost`, rejects negative outcomes at DB + service layer, and commits atomically (`D10`).

### L-D10: Timezone-Aware Daily Activity & Streak Continuity
- **Decision:** Store `user_timezone` (default `"Asia/Kolkata"`) on `user_learning_profiles` plus a configurable late-night grace cutoff (`STREAK_DAY_CUTOFF_HOUR = 3`, meaning `00:00–02:59` local time counts toward the previous study day).
- **Activity log:** One row per `(user_id, activity_local_date)` in `learning_daily_activity` (unique constraint) records whether the day was `COMPLETED` (task passed) or `PROTECTED` (EXP spent).
- **Concurrency/Clock safety:** `activity_local_date` is always computed server-side from UTC `now()` + `user_timezone`, never trusted from the client request body.

### L-D11: EXP Streak Protection, Reallocation & Broken-Streak Refill (No Topic Skipping)
- **Decision:** Handle missed/broken streaks with strict anti-skip protection plus both automatic guard and explicit user refill:
  - **Broken-Day Task Reallocation:** If a student breaks their streak, the exact unfinished task from the broken day **remains allocated to the head node (`queue_position = 1`)** when they come back and restart their streak — EXP and resets NEVER skip a weak topic (`L-I-11`).
  - **Auto-Protection (when enabled) & Explicit EXP Refill:**
    - When `missed_days == 1` and `auto_streak_protection == True` with `exp_balance >= 50`, deduct `50 EXP`, write `PROTECTED` to `learning_daily_activity` for `missed_date`, preserve `streak_cycle_id`, and display an explicit protection notice.
    - Whenever a streak breaks (`current_streak` resets from `N -> 0`), snapshot `recoverable_streak = N` and `recoverable_missed_date = last_activity + 1 day` on `user_learning_profiles` so the user can also click **"Refill Broken Streak (-50 EXP)"** (`POST /api/v1/learning/streak/refill`) once they have `>= 50 EXP` (within the 1-day consecutive protection policy), atomically restoring their streak and writing a `STREAK_PROTECTION_SPEND` ledger row + `PROTECTED` activity row!

### L-D12: Idempotent Streak Milestones (`10, 25, 50, 75, 100` Days)
- **Decision:** Milestones live in a dedicated `user_badges` / `streak_milestone_claims` table keyed cleanly by `(user_id, badge_code, streak_cycle_id)` with a unique constraint.
- **Why:** If a student breaks a streak at day 15 and later reaches day 10 again in a *new* cycle (`streak_cycle_id + 1`), policy is explicit (see `L-O4` below); inside the **same** streak cycle, concurrent retries can never award `+100 EXP` or a badge twice.

### L-D13: Strictly Comparable Improvement Achievements (Section 9)
- **Decision:** An improvement badge (e.g., `Weakness Conqueror` for `skill_id`) unlocks **only** when ALL conditions hold:
  1. Baseline observation came from a `COMPLETED` session (`>= 4` evaluated answers) with `score < LEARNING_WEAKNESS_THRESHOLD` (e.g. `55.0`) on a **directly targeted `skill_id`** (excluding D2-widened fallback slots).
  2. Candidate completed **at least `MIN_TASKS_FOR_BADGE = 2`** learning tasks mapped to that `skill_id` after the baseline session.
  3. A subsequent `COMPLETED` session evaluates the **same canonical `skill_id`** at `question.difficulty >= baseline_difficulty` with `score >= LEARNING_IMPROVED_SCORE` (e.g. `75.0`) and `delta >= LEARNING_MIN_SCORE_GAIN` (`+20.0`).
  4. Unique constraint on `(user_id, badge_code, context_key)` (`context_key = f"skill:{skill_id}"`) prevents duplicate achievement EXP awards.

### L-D14: Strict Privacy & Data Retention Scope (`D6`, `O10`)
- **Decision:** Never store raw resume dumps, contact info, work history, or unrelated PII in any learning table. `user_weaknesses` and `daily_learning_tasks` store only `skill_id`, short gap tags derived from `interview_answers`, and learning prompts. User account deletion cascades cleanly (`ON DELETE CASCADE`) across all learning/gamification tables.

### L-D15: Test Isolation, Mocked LLMs & Evaluation Guard (`D12`, `D13`)
- **Decision:** All tests run exclusively against `intervai_test` (`conftest.py` DB guard enforced), mock all LLM calls (`-m "not live"`), and freeze time via explicit `now_provider` injection for streak/midnight/timezone boundary tests (zero `time.sleep` flakiness).

### L-D16: Reversible Migrations Tested on Copy DB First (`D13`)
- **Decision:** Every schema/data migration in `alembic/` must implement exact `upgrade()` and `downgrade()`, be proven (`upgrade -> downgrade -> upgrade`) on a `pg_dump` copy database (`intervai_mig_copy`) before running on `intervai`.

---

## 3. Open Product & Tuning Thresholds (`L-O1` to `L-O6`, Configurable in `config.py`)

| ID | Question / Setting | Recommended Default | Config Key(s) |
|---|---|---|---|
| `L-O1` | **Task verification score cutoff** | Pass at composite/rubric score `>= 55.0` (0–100) | `LEARNING_TASK_PASS_SCORE = 55.0` |
| `L-O2` | **Streak protection EXP cost** | Fixed `50 EXP` per missed day (auto-applied once per gap day if user enabled protection, max `1` consecutive protected day before reset) | `STREAK_PROTECTION_COST_EXP = 50`, `MAX_CONSECUTIVE_PROTECTED_DAYS = 1` |
| `L-O3` | **EXP reward schedule** | Regular task: `+25 EXP`; Milestone bonuses: `10d:+100, 25d:+250, 50d:+500, 75d:+750, 100d:+1200`; Improvement badge: `+150 EXP` | `EXP_TASK_BASE`, `STREAK_MILESTONE_REWARDS`, `EXP_IMPROVEMENT_BADGE` |
| `L-O4` | **Milestone re-claim after streak reset** | Badge unlocked once permanently per user (`user_badges`); bonus EXP claimed **at most once per milestone tier lifetime** (prevents intentional streak-break farming at day 11!) | `MILESTONE_BONUS_ONCE_PER_USER = True` |
| `L-O5` | **Adaptive task difficulty** | Tasks start at `max(1, min(MAX_QUESTION_LEVEL, user_skill_level))` and step from `core_mechanism` -> `practical_usage` -> `edge_case_debug` within the skill | `MAX_QUESTION_LEVEL = 4` |
| `L-O6` | **Missed-day recovery vs spend** | If missed `1` day cleanly within `48h`, allow spending `50 EXP` OR optional 1-per-month "double-task recovery" (complete missed + today's task); never skip the queued topic | `RECOVERY_DOUBLE_TASK_MONTHLY_LIMIT = 1` |

> **Important Tuning Rule:** Just like `O2` (promotion thresholds) in the interview engine, lock initial values in `app/core/config.py`, ship MVP (Weaknesses + Micro-Task Queue + Streaks) first, and recalibrate EXP economy values after 2–3 weeks of real student telemetry.

---

## 4. Proposed Database Schema Overview

All new tables link cleanly to existing `users`, `skills`, `interview_sessions`, and `question_bank_questions`:

1. **`user_learning_profiles`** (1 row per user)
   - `user_id` (PK / unique FK `users.id` cascade), `exp_balance` (`INTEGER NOT NULL DEFAULT 0 CHECK (exp_balance >= 0)`), `current_streak` (`INTEGER NOT NULL DEFAULT 0`), `longest_streak` (`INTEGER NOT NULL DEFAULT 0`), `streak_cycle_id` (`INTEGER NOT NULL DEFAULT 1`), `recoverable_streak` (`INTEGER NOT NULL DEFAULT 0`), `recoverable_missed_date` (`DATE`), `last_activity_local_date` (`DATE`), `user_timezone` (`VARCHAR(64) DEFAULT 'Asia/Kolkata'`), `auto_streak_protection` (`BOOLEAN DEFAULT TRUE`), `updated_at`.
2. **`user_weaknesses`**
   - `id` (UUID PK), `user_id` (FK), `skill_id` (FK `skills.id`), `subtopic_key` (`VARCHAR(100)` lowercase), `subtopic_display` (`VARCHAR(120)`), `source_session_id` (FK `interview_sessions.id`), `baseline_difficulty` (`INTEGER`), `baseline_score` (`FLOAT`), `latest_score` (`FLOAT`), `severity_score` (`FLOAT`), `priority_score` (`FLOAT`), `identified_gaps` (`JSON`), `occurrence_count` (`INTEGER DEFAULT 1`), `status` (`OPEN | IN_PROGRESS | READY_FOR_REASSESSMENT | IMPROVED`), `last_practiced_at` (`TIMESTAMPTZ`), `created_at`, `updated_at`.
   - Unique index: `(user_id, skill_id, subtopic_key)`.
3. **`daily_learning_tasks`**
   - `id` (UUID PK), `user_id` (FK), `weakness_id` (FK `user_weaknesses.id`), `skill_id` (FK `skills.id`), `queue_position` (`INTEGER NOT NULL`), `step_index` (`INTEGER NOT NULL DEFAULT 1`), `task_family` (`VARCHAR(50)` indexed), `task_type` (`VARCHAR(50)`), `subtopic_key` (`VARCHAR(100)` indexed), `difficulty` (`INTEGER`), `source` (`baseline | bank | llm`), `source_question_id` (UUID nullable), `slot_status` (`PENDING | GENERATING | READY | FAILED`), `version` (`INTEGER DEFAULT 1`), `title` (`VARCHAR(200)`), `concept_brief` (`TEXT`), `prompt_text` (`TEXT`), `expected_key_points` (`JSON`), `normalized_hash` (`VARCHAR(64)` indexed), `embedding` (`JSON`), `embedding_model` (`VARCHAR(100)`), `status` (`PENDING | ACTIVE | COMPLETED | CANCELLED`), `last_attempt_score` (`FLOAT`), `attempts_count` (`INTEGER DEFAULT 0`), `completed_at` (`TIMESTAMPTZ`), `completed_local_date` (`DATE`), `idempotency_key` (`VARCHAR(128)`), `created_at`.
   - Indexes: `(user_id, status, queue_position)`, `(user_id, skill_id, task_family, completed_at)`, `(user_id, normalized_hash)`.
4. **`learning_task_attempts`**
   - `id` (UUID PK), `task_id` (FK `daily_learning_tasks.id` cascade), `user_id` (FK), `attempt_number` (`INTEGER`), `user_response` (`TEXT`), `score` (`FLOAT`), `passed` (`BOOLEAN`), `feedback` (`TEXT`), `missing_points` (`JSON`), `evaluator_provider`, `created_at`.
5. **`exp_transactions`** (append-only ledger)
   - `id` (UUID PK), `user_id` (FK), `delta_exp` (`INTEGER NOT NULL`), `balance_after` (`INTEGER NOT NULL CHECK (balance_after >= 0)`), `tx_type` (`TASK_COMPLETION | STREAK_MILESTONE | IMPROVEMENT_BADGE | STREAK_PROTECTION_SPEND`), `reference_id` (`VARCHAR(128)`), `idempotency_key` (`VARCHAR(128)` UNIQUE NOT NULL), `description` (`TEXT`), `created_at`.
6. **`learning_daily_activity`**
   - `id` (UUID PK), `user_id` (FK), `activity_local_date` (`DATE NOT NULL`), `activity_type` (`COMPLETED | PROTECTED`), `streak_cycle_id` (`INTEGER NOT NULL`), `streak_day_number` (`INTEGER NOT NULL`), `task_id` (FK nullable), `exp_delta` (`INTEGER DEFAULT 0`), `created_at`.
   - Unique index: `(user_id, activity_local_date)`.
7. **`user_badges`**
   - `id` (UUID PK), `user_id` (FK), `badge_code` (`VARCHAR(80)`), `badge_name` (`VARCHAR(120)`), `category` (`STREAK_MILESTONE | IMPROVEMENT`), `context_key` (`VARCHAR(128)`), `metadata_json` (`JSON`), `awarded_at`.
   - Unique index: `(user_id, badge_code, context_key)`.

---

## 5. System Invariants (`L-I-01` to `L-I-14`)

1. **`L-I-01`**: A task is credited `COMPLETED` **only** when a non-empty response passes `LEARNING_TASK_PASS_SCORE`; passive GETs/logins never grant EXP or advance streaks.
2. **`L-I-02`**: Every `exp_balance` change writes an `exp_transactions` ledger entry in the same DB transaction (`D10`); `exp_balance` equals `SUM(delta_exp)` and is never `< 0`.
3. **`L-I-03`**: Submitting the same `idempotency_key` (or submitting twice for an already-`COMPLETED` task) returns the recorded completion result without double-crediting EXP or advancing streak twice (`D11`).
4. **`L-I-04`**: `ABANDONED` or `EVALUATION_FAILED` interviews **never** create/update `user_weaknesses`, plan queues, or `IMPROVEMENT` badges (`O4`).
5. **`L-I-05`**: Every `user_weaknesses` and `daily_learning_tasks` row resolves cleanly to a canonical lowercase `skills.id` (`D7`); zero hardcoded tech names in selection/generation services.
6. **`L-I-06`**: Consecutive active tasks for a user rotate across open weaknesses and never repeat the same `task_family` back-to-back for the same `skill_id`.
7. **`L-I-07`**: No micro-task repeats an identical `normalized_hash`, already-used `source_question_id` within the lookback window, or semantic similarity `>= 0.80` against the user's last 10 tasks for that skill.
8. **`L-I-08`**: Micro-task prompts are plain, readable English (`<= 35` words, `<= 2` sentences, no stacked clauses), verified by a deterministic validator before persistence.
9. **`L-I-09`**: Opening `/api/v1/learning/dashboard` or `/today` makes **zero synchronous LLM calls** (`D8`).
10. **`L-I-10`**: Hybrid plan refresh preserves all `COMPLETED` tasks and never loses an `IN_PROGRESS` active task.
11. **`L-I-11`**: Streak EXP protection keeps the missed task queued at the front (EXP protects the streak counter, never skips learning gaps).
12. **`L-I-12`**: Streak milestones grant bonus EXP at most once per `(user_id, milestone_tier)` (per `L-O4`), protected by DB unique constraints under concurrent requests.
13. **`L-I-13`**: `Weakness Conqueror` / improvement badges require `COMPLETED` baseline `< threshold`, `>= 2` completed tasks on that `skill_id`, and a later `COMPLETED` interview on the **same `skill_id`** at `difficulty >= baseline_difficulty` scoring `>= LEARNING_IMPROVED_SCORE`.
14. **`L-I-14`**: All learning & gamification tests run against `intervai_test` only (`D13`) with mocked LLMs (`D12`) and injected deterministic clocks.

---

## 6. Candy-Crush Saga Roadmap UI Architecture (Module L6)

A dedicated route (`/learning`, separate from `/dashboard` and active interview screens) implemented with **React + Tailwind CSS v4 + Lucide Icons** (no extra animation packages required; spring/bounce/squash motion via CSS keyframes):

1. **The Saga Map (Spatial Progression):**
   - Responsive mobile-first portrait column centered on desktop (`max-w-[440px]`–`max-w-[480px]`) with pastel candy-themed illustrated backdrop and subtle scroll parallax layers.
   - Smooth **S-curved winding SVG path** running **bottom (`Day 1`) -> top (`Day 15–20`)**, with numbered circular level nodes anchored cleanly along computed SVG curve coordinates.
   - Three node states:
     - **Completed:** Glossy bright gradient circle + **1 to 3 gold stars** beneath (`55–69 -> 1`, `70–84 -> 2`, `85+ -> 3`).
     - **Current / Unlocked:** Larger pulsing/glowing ring node (`#` Day number + allocated skill badge). Auto-scrolls smoothly to focus the current active Day node on initial page load.
     - **Locked:** Desaturated slate node with `Lock` icon (both queued future days awaiting prior completion and unallocated slots beyond current weaknesses).
2. **Social Signifiers (Passive Competition, Privacy-Safe):**
   - Anonymized cohort/peer avatar pins anchored directly next to the Day nodes peers are currently on (derived cleanly from anonymized DB aggregates or neutral pace benchmarks — never fake PII).
   - Bouncing avatar pin on the current user's active Day node; compact milestone badge on peers sitting on milestone nodes (`Day 5/10/15/20`).
3. **Chunky Game-Loop Modal (`LearningNodeModal`):**
   - Clicking any **Completed** or **Current/Unlocked** node opens a centered, high-contrast, glossy modal with spring pop-in animation and tactile hover/squash buttons:
     - **Ribbon Banner Header:** Day number & Skill/Subtopic tag (e.g., `"Day 4 · HashMap"`).
     - **Objectives Cards:** Icon cards (`Target Score >= 55`, `+25 EXP Reward`, `Expected Key Points count`).
     - **Booster Bar:** 3 toggleable pre-study helper slots with checkmarks when selected (e.g., *Concept Brief Open*, *Key-Point Checklist Hint*, *2-Min Example Reminder* — real study helpers, not EXP cheats).
     - **Mini-Leaderboard:** Compact 3-row anonymized benchmark scores for that Day level.
     - **Glossy 3D Green `"PLAY"` / `"START TASK"` CTA Button:** Expands the inline 3–5 min verification workspace (`concept_brief`, `prompt_text`, textarea, submit).
     - **Win / Fail States + Preview Toggle:** Includes real submission feedback PLUS a demo toggle to preview both **Post-Level Win** (1–3 animated gold stars filling up + EXP burst + `"NEXT"` button) and **Fail / Retry** (`Out of Moves / Needs Review` icon + missing key points + oversized `"RETRY"` button).
4. **Top Roadmap HUD & EXP Refill Drawer:**
   - Sticky top bar inside `/learning`: **Streak pill** (`current_streak`), **EXP Balance**, **Roadmap progress** (`X / 20 days`), **Weakness Explorer / History drawer**, and explicit **"Refill Broken Streak (-50 EXP)"** button whenever `recoverable_streak > 0`.
