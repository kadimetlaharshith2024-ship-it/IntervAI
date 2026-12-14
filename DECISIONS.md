# IntervAI Project Decisions Log

## Decision Format
- **What**: The decision made
- **Why**: Rationale
- **Alternative**: What else was considered
- **Date**: When decided

---

## 2026-12-14: Phase 0 - Database Verification
- **What**: Run real count queries to verify actual question/skill counts before proceeding
- **Why**: Earlier findings were inconsistent (224 questions / 14 skills vs 7 skills x 16 topics). Need ground truth.
- **Alternative**: Trust previous findings (rejected - data inconsistency detected)

## 2026-12-14: Phase 1 - Skill Tables Design
- **What**: Create `skills` and `skill_aliases` tables with proper indexes
- **Why**: Database should be single source of truth; in-memory YAML loading is not scalable
- **Alternative**: Keep YAML-only approach (rejected - doesn't support resolve_skill with fuzzy matching)

## 2026-12-14: Phase 1 - normalize_skill() Implementation
- **What**: Single normalize_skill() function used everywhere (resume parsing, question storage, matching)
- **Why**: Consistency across all skill handling; "reactjs" vs "react.js" vs "react js" must resolve to same canonical
- **Alternative**: Multiple normalization functions per module (rejected - leads to drift)

## 2026-12-14: Phase 3 - Session Creation Zero LLM Calls
- **What**: Session creation must make ZERO LLM calls; Q1-3 from DB only
- **Why**: Current implementation makes LLM calls during session creation causing delays; first 2 questions were project-based
- **Alternative**: Keep LLM calls but optimize (rejected - violates "candidate must never wait" requirement)

## 2026-12-14: Phase 3 - Slot State Machine
- **What**: PENDING -> GENERATING -> READY | FAILED with atomic transitions
- **Why**: Prevent race conditions where two workers generate same slot
- **Alternative**: In-memory locks (rejected - doesn't work across multiple API processes)

## 2026-12-14: Phase 3 - Bounded Wait for Q4
- **What**: Wait ~8s for Q4 READY, then fallback to skill bank question
- **Why**: Candidate must never wait indefinitely or get 500 errors
- **Alternative**: Block until ready (rejected - violates "candidate must never wait")

## 2026-12-14: Concurrency - Worker Pools
- **What**: Bounded ThreadPoolExecutor pools, separate for project gen vs evaluation
- **Why**: Prevent starvation of live-session project generation by evaluation jobs
- **Alternative**: Single pool (rejected - priority inversion risk)

## 2026-12-14: Phase 2 - Seeding Target
- **What**: Target 30 questions per (skill, difficulty) bucket, no hard cap
- **Why**: High default ensures coverage; "no hard cap" allows continuous improvement
- **Alternative**: Fixed 10 per bucket (rejected - insufficient for varied interviews)

## 2026-12-14: Phase 2 - Quality Gates
- **What**: Exact dedupe (normalized_hash), FastEmbed near-duplicate rejection, answerability in 1-3 min
- **Why**: Prevent duplicates and low-quality questions
- **Alternative**: Manual review only (rejected - doesn't scale)

## 2026-12-14: Testing - LLM Mocking
- **What**: All tests mock LLM; no real LLM calls in test suite
- **Why**: Deterministic tests, no API costs, no rate limit issues
- **Alternative**: Real LLM in tests (rejected - flaky, expensive)