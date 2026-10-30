# Root-Cause Diagnosis: Backend Generation Timeout in Session `fd02e99e`

## 1. Incident Overview
- **Session ID**: `fd02e99e-deb4-45e5-891e-02bfa32b1647`
- **Candidate Resume ID**: `6500bc59-a9b8-414b-927c-3456350997be`
- **Incident State**: Turn 7 generation attempt at **Level 5** following a previous answer score of **94.5/100** on Question 6.
- **Symptom**: User in the frontend cockpit observed the red banner `"Backend Generation Timeout"` and subsequent retries also failed.

---

## 2. Session Context & Sequence of Questions

Prior to the timeout, 6 questions were generated, answered, and evaluated:

| Turn | Question ID | Target Entity | Category | Difficulty | Evaluated Score | Latency | Result |
|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| **Q1** | `3fed78b9...` | C | Fundamentals | Level 2 | — | 8.86s | Accepted (`trc_857b5b1bd601`) |
| **Q2** | `94824ed1...` | C++ | Fundamentals | Level 2 | 95.55 / 100 | 6.81s | Accepted (`trc_a3c26c06581e`) |
| **Q3** | `72e44b4d...` | C++ | Implementation | Level 3 | 90.50 / 100 | 10.01s | Accepted (`trc_9513056c1847`) |
| **Q4** | `00a3b97a...` | C++ | Fundamentals | Level 4 | 93.00 / 100 | 8.10s | Accepted (`trc_fdccdf3a689a`) |
| **Q5** | `51f9d316...` | CSS / React | Architecture | Level 5 | 90.75 / 100 | 9.51s | Accepted (`trc_a544bdaf8737`) |
| **Q6** | `4bca05ee...` | Hibernate | Architecture | Level 5 | 94.50 / 100 | 5.57s | Accepted (`trc_c1e99398b5ac`) |

On Question 6, the candidate scored **94.50/100** with high confidence. Under adaptive selection Rule 4 (Difficulty Escalation / Seniority Probing on high-mastery topics), the engine selected:
- **Strategy**: `DIFFICULTY_ESCALATION`
- **Target Entity**: `Hibernate`
- **Target Project**: `Distributed Inventory and Order Consistency System`
- **Category**: `Failure-Mode`
- **Requested Difficulty**: `Level 5`

---

## 3. Retrieval Trace Breakdown for Timeout Turn

### Attempt 1 & 2 Breakdown (`trc_770d4236401d`)
- **Trace ID**: `trc_770d4236401d`
- **Request ID**: `req_c17205f1`
- **Timestamp**: `2026-10-30 02:03:55 UTC+05:30`

#### Per-Stage Latencies:
| Pipeline Stage | Latency (ms) | Latency (s) |
|:---|:---:|:---:|
| `db_preload` | 5.24 ms | 0.005s |
| `retrieval` | 19.68 ms | 0.020s |
| `rerank` | 0.06 ms | 0.000s |
| `context_assembly` | 0.49 ms | 0.000s |
| `llm_call_1` (Attempt 1) | **4,286.60 ms** | **4.29s** |
| `llm_call_2` (Attempt 2) | **6,870.15 ms** | **6.87s** |
| `validation` | 382.11 ms | 0.38s |
| **Total Turn Latency** | **11,604.72 ms** | **11.60s** |

#### Per-Attempt Rejection Analysis:
- **Attempt 1**:
  - LLM call took 4,286.60 ms.
  - Validation: **REJECTED** with code `duplicate_question`:
    `REJECTED: Question is semantically duplicate with existing Question ID '4bca05ee-8b0b-4dab-bc71-32139f0d3a36' (Cosine: 0.872 >= 0.82).`
  - Remaining Budget before Attempt 2: $\approx 12,000\text{ ms} - 4,500\text{ ms} = 7,500\text{ ms} \ge 2,500\text{ ms}$ threshold. Attempt 2 was therefore triggered.
- **Attempt 2**:
  - LLM call took 6,870.15 ms.
  - Validation: **REJECTED** with code `duplicate_question`:
    `REJECTED: Question is semantically duplicate with existing Question ID '4bca05ee-8b0b-4dab-bc71-32139f0d3a36' (Cosine: 0.872 >= 0.82).`
- **Remaining Budget at Abort**:
  $$\text{Remaining Budget} = 12,000.00\text{ ms} - 11,604.72\text{ ms} = \mathbf{395.28\text{ ms}}$$
  Because $395.28\text{ ms} < 2,500\text{ ms}$ (`MIN_LLM_CALL_BUDGET`), a 3rd attempt could not be triggered. The pipeline cleanly aborted and returned `EVIDENCE_UNAVAILABLE`.

---

## 4. Frontend Retry Behavior & State Integrity

17 seconds later, the user clicked **Retry** in the frontend cockpit, issuing a second generation request:
- **Trace ID**: `trc_0c62f0c16624`
- **Timestamp**: `2026-10-30 02:04:12 UTC+05:30`
- **Per-Stage Latencies**:
  - `db_preload`: 7.65 ms
  - `retrieval`: 23.92 ms
  - `context_assembly`: 0.50 ms
  - `llm_call_1`: 4,569.01 ms (Rejected: Cosine 0.878 $\ge 0.82$)
  - `llm_call_2`: 4,921.24 ms (Rejected: Cosine 0.878 $\ge 0.82$)
  - `validation`: 355.10 ms
  - **Total**: 9,922.33 ms
- **Rejection Code**: `duplicate_question` (Cosine 0.878 $\ge 0.82$ against Question `4bca05ee`).
- **Turn & State Integrity Audit**:
  - **Did Retry create a duplicate question?** **NO**. No row was inserted into `interview_questions`. Total question count remained exactly 6.
  - **Did Retry skip a turn number?** **NO**. `completed_questions` and session progress remained consistent at Turn 6.
  - **User Impact**: The user was unable to proceed because every retry selected the exact same target and category (`Hibernate`, `Failure-Mode`, Level 5), and the LLM continually generated questions semantically identical to Question 6.

---

## 5. Root Cause Classification

Among the four candidate root causes:
- **(a) Slow Gemini call**: **PARTIAL FACTOR**. Gemini calls took 4.3s and 6.9s (11.2s total LLM time across two attempts), leaving only 395ms remaining.
- **(b) Validation rejection leaving no time for Attempt 2**: **PRIMARY DRIVER**.
  Attempt 1 was rejected for semantic duplication. Attempt 2 was triggered within budget, but also generated a duplicate, exhausting the total 12.0s budget and leaving no remaining budget ($< 2.5\text{s}$) for rotation to a backup candidate.
- **(c) Slow retrieval / cold cache**: **DISPROVEN**.
  `db_preload` took 5.24 ms and `retrieval` took 19.68 ms. Retrieval was sub-25ms and fully warm.
- **(d) Evidence gate rejected all targets**: **DISPROVEN**.
  Evidence was retrieved and validated. The failure occurred during downstream LLM question generation because Gemini lacked sufficient phrasing and angle diversity at Level 5.

---

## 6. Fixes Implemented & Planned for Phases 1 & 2

1. **Pre-generation & Background Backup Pool (Phase 1.1, 1.2)**:
   - Compute and pre-validate questions in the background as soon as an answer is scored.
   - Maintain a backup pool of 2–3 pre-validated breadth questions. If Attempt 1 fails and time is tight, serve a pre-validated backup immediately rather than timing out.
2. **Frontend UX & Auto-Retry Handling (Phase 1.4)**:
   - Replace the red `"Backend Generation Timeout"` banner with a neutral, animated `"Preparing your next question..."` state with automatic exponential backoff (1s / 2s / 4s).
3. **Level 5 Prompt Phrasing & Failure Shapes (Phase 2.1)**:
   - Distinct per-level prompt templates with incident/competing-constraint framing to ensure Level 5 questions never duplicate standard architecture questions.
4. **Candidate Rotation on Validation Rejection**:
   - When Attempt 1 is rejected for semantic duplication on a topic, immediately rotate to the next candidate target rather than retrying the same topic with the same LLM temperature.
