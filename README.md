# IntervAI — AI Technical Interview & Personalised Learning Platform

IntervAI is an end-to-end AI technical interviewing and personalised learning platform. It parses candidate resumes under strict privacy and scope guards, conducts fixed 6-slot technical interviews grounded in skills and projects, runs post-interview rubric evaluation with EWMA skill-level tracking, and converts interview weaknesses into a gamified daily learning roadmap.

---

## Key Features

### 1. Resume Parsing, Privacy & Strict Scope
- **PII Redaction**: Sanitizes raw resume text at ingestion via `privacy_guard.py` (phone numbers, emails, obfuscated handles, LinkedIn/GitHub URLs) and drops header/contact blocks before chunking or embedding.
- **Strict Scope Extraction**: Extracts and stores **skills/technologies** (normalized against a DB-backed `skills` / `skill_aliases` taxonomy) and **projects** (with associated technologies and claims) using a layout-based parser (`relationship_service.py`). Re-analysis replaces rather than duplicates project records.
- **Prompt-Injection Hardening**: Candidate evidence and answers pass through `injection_guard.py` and are wrapped in XML delimiters so untrusted text is treated strictly as data during generation and evaluation.

### 2. Fixed 6-Slot Interview Engine
- **Zero-LLM Session Start**: `POST /api/v1/sessions/start` creates all 6 `InterviewQuestion` slots atomically in a single DB transaction (`slot_position` 1–6).
  - **Slots Q1–Q3 (Skill Bank)**: Selected from the question bank using the **Option C difficulty ramp** (`base - 1`, `base`, `base + 1`, capped by `MAX_QUESTION_LEVEL`, default `4`) with tight band shifting, prominence/recency skill ordering, soft cross-session exclusion, and widening fallback (returns HTTP `503` only if the bank has zero active questions).
  - **Slots Q4–Q6 (Resume-Grounded Projects)**: Initialized with eligibility-only baseline templates and upgraded in place via a bounded background pool using Gemini **compare-and-swap (CAS)** transitions (`source='llm'`, `version=2`), validated against 11 distinct project archetypes (`PROJECT_ARCHETYPES`) and word caps.
- **Idempotent Flow & Recovery**: Slot-ordered `1 → 6` progression, read-only `GET /state`, idempotent `POST /evaluation/submit`, ended-session `400` guards, startup recovery for stuck `GENERATING` slots, and periodic abandonment cleanup (`SESSION_ABANDONMENT_HOURS=24`).

### 3. Hybrid RAG & Question Bank
- **Hybrid Retrieval**: Combines vector search (`FastEmbed` `BAAI/bge-small-en-v1.5`, 384-d), knowledge-graph relationships, and lexical matching with reranking and token-budgeted context assembly (`backend/app/services/rag/`).
- **Quality & Calibration Gates**: Enforces difficulty word caps, duplicate similarity rejection (`RAG_DUPLICATE_SIMILARITY_THRESHOLD=0.82`), target-entity evidence grounding, and `key_points` checks.
- **Offline Bank Seeding**: Resumable CLI seeding (`backend/seed_question_bank.py`) with alias normalization, `skill_coverage` auto-refresh, and usage tracking (`question_usage_history`, `candidate_question_history`).

### 4. Post-Interview Evaluation & Skill Leveling
- **Non-Blocking Background Evaluator**: Ending an interview triggers a bounded worker pool (`BACKGROUND_EVAL_MAX_WORKERS=3`) that scores the latest answer per slot in place across 6 rubric dimensions with retries and backoff, exposed via UI polling and `POST .../retry-evaluation`.
- **EWMA Level Progression**: Updates per-user, per-skill levels and overall score once per `COMPLETED` session (requires `>= 4` evaluated answers) using EWMA (`alpha=0.3`) with hysteresis (`LEVEL_HYSTERESIS_MARGIN=3.0`) and `±1` step caps.

### 5. Personalised Learning & Gamification (`/learning` & `/rewards`)
- **Weakness Extraction (`WeaknessService`)**: Extracts actionable weaknesses from `COMPLETED` interviews (`score < 65.0`) with tier prioritization and idempotency.
- **Daily Roadmap & Circular Rotation**: Organizes tasks into a linear Saga Map (`SagaMap.jsx`, up to 50 nodes) using circular LRU rotation across 6 task families (`<= 35` words, target `25`), anti-repeat guards, `TaskEvaluator`, and CAS LLM upgrades.
- **Atomic EXP Ledger & Streaks**: Timezone-safe daily streaks (`Asia/Kolkata`, `3:00 AM` cutoff), `50 EXP` streak protection (max 1 consecutive protected day), `40 EXP` task retry, `25 EXP` base task reward (`+10` perfect bonus), `150 EXP` Weakness Conqueror badge bonus, and streak milestones (`10`, `25`, `50`, `75`, `100` days).
- **Calendar-Year Heatmap & Rewards Store**: GitHub-style learning contribution heatmap (`LearningContributionHeatmap.jsx`), Streak Points (`SP`) conversion, collectible badges (`Good Starter` through `Grand Legend`), and merch milestones (`IntervAI T-Shirt`, `IntervAI Hoodie`).

### 6. Auth, Student Profile & Admin Dashboard
- JWT authentication (`bcrypt` + `PyJWT`) with separate student and admin routes.
- Guided student profile onboarding (`/profile` with registration number support) and an `/admin` dashboard for platform oversight.

---

## System Architecture

```mermaid
flowchart TD
    Resume[Candidate Resume PDF] --> Privacy[Privacy Guard & PII Redaction]
    Privacy --> Parser[Layout Parser & Strict Scope Extraction]
    Parser --> Skills[Skill Taxonomy & Aliases DB]
    Parser --> Projects[Projects, Claims & Relationships]
    Parser --> Chunks[Chunking & FastEmbed Vectors]

    Skills --> Start[Session Start: 6-Slot Tx]
    Projects --> Start
    Start --> Q13[Q1-Q3: Skill Bank - Option C Ramp]
    Start --> Q46[Q4-Q6: Project Baselines -> CAS LLM Upgrade]

    Q13 --> Session[Active Interview Session]
    Q46 --> Session
    Chunks --> HybridRAG[Hybrid Vector + Graph + Lexical RAG]
    Projects --> HybridRAG
    HybridRAG --> Q46

    Session --> Eval[Post-Interview Background Evaluator]
    Eval --> Levels[EWMA Skill Level Updates]
    Eval --> Weakness[Weakness Extraction]
    Weakness --> Learning[Daily Learning Roadmap & Saga Map]
    Learning --> Gamification[EXP Ledger, Streaks & Rewards]
```

---

## Tech Stack

### Backend
- **Framework**: Python 3.11+, FastAPI, Uvicorn, Pydantic v2 (`pydantic-settings`)
- **Database & Migrations**: PostgreSQL, SQLAlchemy 2.0, Alembic
- **AI / NLP / Retrieval**: `google-genai` (default `gemini-3.1-flash-lite`), `fastembed` (`BAAI/bge-small-en-v1.5`), `pdfplumber`, spaCy (`en_core_web_sm` optional warmup)
- **Auth & Security**: `bcrypt`, `pyjwt`, `email-validator`, prompt-injection guard
- **Testing**: Pytest (guarded to run only against `intervai_test`)

### Frontend
- **Framework**: React 19, Vite 8, React Router 7
- **Styling & Motion**: Tailwind CSS 4, PostCSS, Framer Motion, Lucide React
- **HTTP & Testing**: Axios, Vitest, React Testing Library, JSDOM, oxlint

---

## Project Structure

```text
IntervAI/
├── backend/
│   ├── alembic/                      # Database migrations
│   ├── app/
│   │   ├── api/v1/endpoints/         # FastAPI routers (auth, resumes, skills, sessions, evaluation, learning, admin, etc.)
│   │   ├── core/                     # Config, database session, security helpers
│   │   ├── models/                   # SQLAlchemy ORM models (user, admin, resume, skill, project, relationship, rag, question_bank, interview, learning)
│   │   ├── resources/                # Skill alias YAML files
│   │   └── services/
│   │       ├── evaluation/           # Rubric, scorecard, injection guard, evaluator, validator
│   │       ├── learning/             # Weakness, plan, task generator/validator/evaluator, gamification, achievements
│   │       ├── llm/                  # Provider abstraction (gemini, openai, mock, fake)
│   │       ├── rag/                  # Chunking, embeddings, claims, retrievers, reranker, context assembler, generator, validator
│   │       ├── adaptive_selection_service.py
│   │       ├── background_evaluation.py
│   │       ├── entity_service.py
│   │       ├── privacy_guard.py
│   │       ├── question_bank_service.py
│   │       ├── relationship_service.py
│   │       ├── session_service.py
│   │       ├── slot_state_machine.py
│   │       └── user_skill_level_service.py
│   ├── tests/                        # Backend test suite (intervai_test DB guard in conftest.py)
│   ├── requirements.txt
│   └── seed_question_bank.py         # Offline resumable question bank seeder
├── frontend/
│   ├── src/
│   │   ├── components/               # Layout, route guards, upload modal, scorecard, learning/ (SagaMap, ChunkyLevelModal, GamificationDrawer, Heatmap, RewardsPipeline)
│   │   ├── context/                  # AuthContext, ThemeContext
│   │   ├── pages/                    # Student, interview, learning, rewards, profile & admin pages
│   │   └── App.jsx                   # Route definitions
│   └── package.json
├── rewards/                          # Badge and merch media assets
└── scripts/                          # Evaluation and maintenance scripts
```

---

## Application Routes & API Overview

### Frontend Routes
- **Public**: `/login`, `/register`, `/admin/login`, `/admin/register`
- **Student (protected)**: `/dashboard`, `/profile`, `/resumes`, `/resumes/:resumeId`, `/interview`, `/interview/:sessionId`, `/history`, `/learning`, `/rewards`
- **Admin (protected)**: `/admin`

### Backend API Routers (`/api/v1`)
| Router File | Responsibility |
|---|---|
| `auth.py` | Registration, login, JWT auth, current user & profile |
| `resumes.py` | Resume upload, parsing trigger, listing, detail & re-analysis |
| `skills.py` | Skill taxonomy lookup and candidate skill retrieval |
| `relationships.py` | Extracted projects, technologies, and graph relationships |
| `rag.py` | Hybrid retrieval, embeddings, and grounded generation |
| `sessions.py` | 6-slot interview creation (`/start`), read-only `/state`, end/abandon |
| `evaluation.py` | Idempotent answer submission, post-interview scorecard & retry |
| `question_bank.py` | Bank management, coverage metrics, and selection endpoints |
| `learning.py` | Roadmap/Saga Map, daily tasks, task evaluation, streaks, EXP, badges & rewards |
| `admin.py` | Admin authentication and dashboard analytics |

---

## Quickstart Guide

### Prerequisites
- Python 3.11+
- Node.js 18+ and npm
- PostgreSQL (databases: `intervai` for dev, `intervai_test` for pytest)

### 1. Backend Setup
```bash
cd backend
python -m venv venv

# Windows:
.\venv\Scripts\activate
# Linux/macOS:
source venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
# Edit .env with your DATABASE_URL, LLM_API_KEY, and JWT_SECRET_KEY

alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend Setup
```bash
cd frontend
npm install
cp .env.example .env
# Verify VITE_API_URL=http://localhost:8000/api/v1

npm run dev
```

### 3. Question Bank Seeding (Optional)
```bash
cd backend
python seed_skills.py
python seed_question_bank.py
```

---

## Key Configuration

Core settings live in [`backend/app/core/config.py`](./backend/app/core/config.py) and can be overridden via `backend/.env`:

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `postgresql://postgres:postgres@localhost:5432/intervai` | PostgreSQL connection string |
| `LLM_PROVIDER` | `gemini` | Active LLM provider (`gemini`, `openai`; `mock`/`fake` for tests) |
| `LLM_MODEL_NAME` | `gemini-3.1-flash-lite` | Default model for generation and evaluation |
| `MAX_QUESTION_LEVEL` | `4` | Max skill-bank difficulty served (L5 uncalibrated for 2–3 min answers) |
| `EWMA_ALPHA` | `0.3` | Smoothing factor for post-interview skill level updates |
| `PREFETCH_ENABLED` | `True` | Pre-generation / prefetch flag (`config.py` default; `.env.example` sets `False`) |
| `ADAPTIVE_SELECTION_ENABLED` | `False` | Legacy per-question adaptive selection (disabled in favor of fixed 6-slot flow) |
| `LEARNING_DEFAULT_TIMEZONE` | `Asia/Kolkata` | Timezone for streak day calculations (`STREAK_DAY_CUTOFF_HOUR=3`) |
| `STREAK_PROTECTION_COST_EXP` | `50` | EXP cost to protect a missed streak day |

---

## Testing & Verification

### Backend Tests
> **Safety Guard**: `backend/tests/conftest.py` refuses to run unless the target database is `intervai_test`.

```bash
cd backend
pytest -m "not live" -q --tb=short tests/
```

### Frontend Tests & Lint
```bash
cd frontend
npm test        # Vitest
npm run lint    # oxlint
npm run build   # Production Vite build
```

### Latest Recorded Verification ([PROGRESS.md](./PROGRESS.md))
- **Backend non-live suite**: `611` items passing cleanly on `intervai_test` (including `30/30` learning & gamification tests for Modules L0–L7)
- **Frontend suite**: `10/10` Vitest tests passing, clean `vite build`
- **Live sessions verified**: Post-interview in-place evaluation, EWMA level updates, and Q4–Q6 LLM CAS upgrades (`source='llm'`, `version=2`)

---

## Further Documentation

- [PROGRESS.md](./PROGRESS.md) — Current milestone status, module history, and open follow-up items
- [DECISIONS.md](./DECISIONS.md) — Architectural decisions and trade-offs
- [CHANGES.md](./CHANGES.md) — Detailed change ledger from hardening and quality phases
- [LEARNING_GAMIFICATION_SPEC.md](./LEARNING_GAMIFICATION_SPEC.md) — Specification for the daily roadmap, streaks, EXP ledger, and Saga Map
- [LEARNING_GAMIFICATION_MODULES.md](./LEARNING_GAMIFICATION_MODULES.md) — Module breakdown for L0–L7

---

## License
MIT License. Created by Harshith Reddy and the IntervAI team.
