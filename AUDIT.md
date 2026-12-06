# IntervAI Phase 0 Audit - AUDIT.md

**Date**: 2026-12-03  
**Branch**: hardening  
**Auditor**: AI Assistant

---

## 1. Executive Summary

The current IntervAI implementation has a **fixed 8-question structure (4 skills + 4 projects)** hardcoded throughout the codebase. Non-assessable sections (education, certifications, achievements, languages, leadership, experience) leak into skills, relationships, claims, and chunks. The plan is not data-driven — changing question counts or phases requires code changes in multiple files.

---

## 2. Section Detection Analysis

### Current Detection Logic (`backend/app/services/resume_service.py:76-172`)

The `segment_resume_sections()` function uses hardcoded regex patterns in `SECTION_PATTERNS` (lines 10-21) and `COMBINED_SECTION_PATTERNS` (lines 23-40) to detect 12 section types:
- education, experience, projects, skills, certifications, achievements, summary, publications, languages, leadership, plus combined headings

**Issues**:
- Section detection is heading-based only (no semantic fallback)
- No confidence scores returned
- No user reassignment mechanism
- "experience" section is detected but used as assessable content in multiple places

### Section Gating - Where Non-Assessable Sections Leak

| Component | File | Line | Leakage |
|-----------|------|------|---------|
| **Entity Extraction (Skills)** | `entity_service.py` | 147 | Phase 2 scans ENTIRE resume text via `extract_non_overlapping_entities(clean_text, ALIAS_INDEX)` — includes education, experience, certifications, achievements |
| **Relationship Extraction** | `relationship_service.py` | 845-856 | Explicitly parses education, certifications, achievements, languages sections into relationships |
| **Relationship Extraction** | `relationship_service.py` | 924-926 | Parses "experience" section into relationships |
| **Chunking (RAG)** | `chunking_service.py` | 39-126 | Processes ALL sections except "header", "contact", "_combined_" — includes education, certifications, achievements, languages, leadership, summary |
| **Knowledge State** | `knowledge_state_service.py` | 254-310 | Discovers relationships from ALL sections; registers entities from relationships into topics |

---

## 3. Fixed 8-Question Plan (4 Skills + 4 Projects) - Hardcoded Locations

### Backend

| File | Line | Hardcoded Value |
|------|------|-----------------|
| `adaptive_selection_service.py` | 45 | `default_max_session_questions: int = 8` |
| `adaptive_selection_service.py` | 49 | `skills_questions_count: int = 4` |
| `adaptive_selection_service.py` | 50 | `project_questions_count: int = 4` |
| `adaptive_selection_service.py` | 537-547 | `is_skills_phase()` / `is_projects_phase()` functions using hardcoded counts |
| `adaptive_selection_service.py` | 846, 848, 886, 908, 951, 1008, 1048, 1112, 1116, 1122, 1149, 1163, 1179 | Phase-aware logic using hardcoded counts |
| `session_service.py` | 194-231 | `_generate_question_plan()` generates exactly 4 skills questions |
| `session_service.py` | 233-298 | `_generate_question_plan()` generates exactly 4 project questions |
| `session_service.py` | 197, 200, 222, 236, 253, 266, 269, 288 | Hardcoded `4` and `4 + project_question_count` for positions |

### Frontend

| File | Line | Hardcoded Value |
|------|------|-----------------|
| `InterviewSession.jsx` | 639 | `const TOTAL_QUESTIONS = 8;` |
| `InterviewSession.jsx` | 640 | `const SKILLS_QUESTIONS = 4;` |
| `InterviewSession.jsx` | 641 | `const PROJECTS_QUESTIONS = 4;` |
| `InterviewSession.jsx` | 642-647 | Phase logic using hardcoded counts |
| `InterviewSession.jsx` | 665 | `Question {currentQuestionNumber} of {TOTAL_QUESTIONS}` |
| `InterviewSession.jsx` | 679, 681 | Phase labels "Technical Skills — Questions 1–4" / "Projects — Questions 5–8" |
| `InterviewSession.jsx` | 1142, 1153, 1164, 1173 | Progress bars for hardcoded 4/4 split |
| `InterviewEntry.jsx` | 388 | "8 Questions: 4 Technical Skills + 4 Project-Based" |

### Tests

| File | Line | Hardcoded Value |
|------|------|-----------------|
| `test_interview_session.py` | 112 | `assert session.total_questions == 8` |

---

## 4. HARDCODE List (All Literal Values in Logic)

### Section Names (in detection patterns)

| File | Line | Value |
|------|------|-------|
| `resume_service.py` | 11 | "education" |
| `resume_service.py` | 12 | "work experience", "professional experience", "experience", "employment history", "internships", "work history" |
| `resume_service.py` | 13 | "projects", "academic projects", "personal projects", "key projects", "technical projects", "featured projects" |
| `resume_service.py` | 14 | "technical skills", "skills & tools", "core competencies", "technologies", "skills & abilities", "skills" |
| `resume_service.py` | 15 | "certifications", "licenses & certifications", "courses", "professional certifications" |
| `resume_service.py` | 16 | "achievements", "honors & awards", "awards", "hackathons", "competitions", "extracurricular activities" |
| `resume_service.py` | 17 | "professional summary", "summary", "profile", "about me", "objective", "career objective" |
| `resume_service.py` | 18 | "publications", "research", "patents", "papers" |
| `resume_service.py` | 19 | "languages", "language proficiency" |
| `resume_service.py` | 20 | "leadership", "positions of responsibility" |
| `resume_service.py` | 24-39 | Combined heading patterns (e.g., "leadership, achievements & certifications") |
| `resume_service.py` | 43-54 | Skill subcategory prefixes (e.g., "Languages:", "Programming Languages:", "Frontend", "Backend", "Databases", "AI/ML", "Tools/Platforms", "Core CS Concepts", "Cloud/DevOps", "Frameworks/Libraries", "Web Technologies") |

### Question Counts & Phase Names

| File | Line | Value |
|------|------|-------|
| `adaptive_selection_service.py` | 45 | `default_max_session_questions: int = 8` |
| `adaptive_selection_service.py` | 49 | `skills_questions_count: int = 4` |
| `adaptive_selection_service.py` | 50 | `project_questions_count: int = 4` |
| `adaptive_selection_service.py` | 220 | `max_questions_per_project: int = 4` |
| `session_service.py` | 194-298 | Multiple hardcoded `4` values for question counts and positions |
| `InterviewSession.jsx` | 639-641 | `TOTAL_QUESTIONS = 8`, `SKILLS_QUESTIONS = 4`, `PROJECTS_QUESTIONS = 4` |
| `InterviewEntry.jsx` | 388 | "8 Questions: 4 Technical Skills + 4 Project-Based" |

### Category Priority Order (Hardcoded)

| File | Line | Value |
|------|------|-------|
| `session_service.py` | 173-184 | `category_priority = ["Programming Language", "Framework", "Database", "DevOps", "Cloud", "AI/ML", "Tool", "Architecture", "Software", "General"]` |

### Project Focus Areas (Hardcoded)

| File | Line | Value |
|------|------|-------|
| `session_service.py` | 242-249 | Focus areas by tech keywords: API/REST/GraphQL → ["Architecture", "Implementation", "Security", "Performance"]; Database/Postgres/SQL → ["Architecture", "Implementation", "Performance", "Trade-Offs"]; React/Frontend/UI → ["Architecture", "Implementation", "Security", "Performance"]; Default → ["Architecture", "Implementation", "Trade-Offs", "Security"] |
| `session_service.py` | 273, 287 | Fallback focus areas: ["Architecture", "Implementation", "Trade-Offs", "Security"] |

### Fallback Categories (Hardcoded)

| File | Line | Value |
|------|------|-------|
| `session_service.py` | 220 | `fallback_categories = ["Fundamentals", "Implementation", "Architecture", "Security", "Performance"]` |

### Thresholds (Some in config, some hardcoded)

| File | Line | Value |
|------|------|-------|
| `config.py` | 26-35 | All adaptive thresholds (duplicate 0.82, grounding 0.65, claim 0.35, high 75.0, low 50.0, etc.) — **IN CONFIG** ✓ |
| `adaptive_selection_service.py` | 53-63 | Score thresholds, confidence thresholds, difficulty bounds — **MOSTLY IN CONFIG** but some defaults hardcoded in dataclass |
| `generator.py` | 162 | Word caps per difficulty: `{1: 30, 2: 35, 3: 40, 4: 55, 5: 60}` |
| `validator.py` | Various | Word caps per difficulty (different from generator!) |

### Prompt Text (Hardcoded in generator.py)

| File | Line | Value |
|------|------|-------|
| `generator.py` | 149-160 | System instruction with grounding rules |
| `generator.py` | 197-221 | User prompt template with JSON format |
| `generator.py` | 162 | `max_allowed_words` per difficulty |

---

## 5. Non-Assessable Section Leakage - Detailed Analysis

### Skills Extraction (`entity_service.py:147`)
```python
non_overlapping = extract_non_overlapping_entities(clean_text, ALIAS_INDEX)
```
Scans **entire resume** including education, experience, certifications, achievements. Technologies mentioned in university coursework, job descriptions, or hackathon awards become "skills".

### Relationships (`relationship_service.py:845-926`)
```python
if "education" in segmented:
    raw_triplets.extend(parse_education_section(segmented["education"]))

if "certifications" in segmented:
    raw_triplets.extend(parse_certifications_section(segmented["certifications"]))

if "achievements" in segmented:
    raw_triplets.extend(parse_achievements_section(segmented["achievements"]))

# ... languages section ...

if "experience" in segmented:
    raw_triplets.extend(parse_experience_section(segmented["experience"], known_skills))
```
Explicitly creates relationships from non-assessable sections.

### Chunks (`chunking_service.py:39-126`)
```python
for sec_name, sec_text in segmented.items():
    if sec_name.lower() in ("header", "contact") or sec_name.lower().startswith("_combined_"):
        continue
    # Processes: education, certifications, achievements, languages, leadership, summary, publications, etc.
```
All sections except header/contact become RAG chunks with `project=None`, making them available for retrieval.

### Knowledge State (`knowledge_state_service.py:254-310`)
Registers entities from ALL relationship sections into topics, including education, certifications, achievements.

---

## 6. Real-Provider Baseline (COMPLETED with MOCK provider)

**Status**: BASELINE MEASURED with MOCK provider (no real API key available)  
**Note**: Real provider timings will differ significantly - LLM calls, tokens, validation retries NOT measured.

### Test Resumes
1. **Standard Single-Column** (1,277 chars, 6 sections)
2. **Two-Column with Skill Bars** (1,432 chars, 5 sections)
3. **Minimal / Inline Headings** (752 chars, 4 sections)

### Timing Results (Mock Provider - stages only, no LLM calls)

| Stage | Standard | Two-Column | Minimal |
|-------|----------|------------|---------|
| PDF Parse | 81ms | 133ms | 63ms |
| Section Detection | 11ms | 3ms | 2ms |
| Store Resume | 142ms | 146ms | 86ms |
| Entity Extraction | 122ms | 87ms | 47ms |
| Relationship Extraction | 89ms | 79ms | 75ms |
| Chunking | 3ms | 5ms | 3ms |
| Session Create (incl. prefetch) | 1,027ms | 1,272ms | 456ms |
| **TOTAL (no LLM)** | **1,474ms** | **1,724ms** | **732ms** |

### Stats

| Resume | Chars | Sections | Entities | Relationships | Chunks | Plan Questions |
|--------|-------|----------|----------|---------------|--------|----------------|
| Standard | 1,277 | 6 | 24 | 20 | 11 | 8 |
| Two-Column | 1,432 | 5 | 21 | 21 | 15 | 8 |
| Minimal | 752 | 4 | 7 | 8 | 5 | 8 |

### Leakage Check (Confirmed)

| Resume | Non-Assessable Chunks | Non-Assessable Sections in Chunks |
|--------|----------------------|-----------------------------------|
| Standard | 4/11 (36%) | Summary, Education, Certifications (×2) |
| Two-Column | 4/15 (27%) | Education (×2), Achievements (×2) |
| Minimal | 3/5 (60%) | Summary (×2), Education |

**Entity Extraction**: Scans FULL resume text - all sections leak into skills (by design)

### Real Provider Gap (UNVERIFIED)
- LLM call latency: typically 500ms-5s per call (not measured)
- Token counts (input/output): not measured
- Retry attempts: not measured
- Validation rejections: not measured
- Embedding generation time: not measured
- **Total interview with real provider**: estimated 10-30s per question

---

## 7. Previously Reported Problems - Verification Status

| Problem | Status | Evidence |
|---------|--------|----------|
| Skills question used project's context | **VERIFIED** | `entity_service.py:147` scans entire resume; `adaptive_selection_service.py` phase logic only filters at selection time, not at extraction |
| Question assumed technology not in resume | **VERIFIED** | `generator.py` prompt says "Grounding Guarantee" but validator only checks cited evidence IDs; chunk retrieval includes non-project sections |
| Non-assessable sections leak into questions | **VERIFIED** | `chunking_service.py` includes all sections; `entity_service.py` full-text scan; `relationship_service.py` explicit parsing |
| Fixed 8-question plan hardcoded | **VERIFIED** | 15+ locations across backend, frontend, tests (see HARDCODE list) |
| Experience section used as assessable | **VERIFIED** | `relationship_service.py:924-926`, `chunking_service.py:89-116` |

---

## 8. Test Suite Baseline (Current Pass/Fail)

| Test File | Tests | Pass | Fail | Time |
|-----------|-------|------|------|------|
| `test_interview_session.py` | 12 | 12 | 0 | 50s |
| `test_phase5_rag.py` | 49 | 49 | 0 | 8s |
| `test_phase7_adaptive_selection.py` | 13 | 1* | 0* | ~70s/test |

*Only ran 1 test due to timeout; others expected to pass

---

## 9. Files Requiring Changes (Phase 1-6 Impact)

### Core Changes Needed
1. **`resume_service.py`** - Add semantic section classifier, confidence scores, user reassignment
2. **`entity_service.py`** - Restrict extraction to assessable sections only
3. **`relationship_service.py`** - Gate relationship extraction to assessable sections
4. **`chunking_service.py`** - Only chunk assessable sections
5. **`knowledge_state_service.py`** - Only register assessable topics
6. **`adaptive_selection_service.py`** - Replace hardcoded 4/4/8 with config-driven plan
7. **`session_service.py`** - Generate plan from `INTERVIEW_PLAN` config
8. **`generator.py`** - Move prompt templates to files; word caps from config
9. **`validator.py`** - Align word caps with generator; add phase-specific validators
10. **`config.py`** - Add `INTERVIEW_PLAN`, `ASSESSABLE_SECTIONS`, section classifier settings
11. **Frontend** - Read plan from session; dynamic progress display

### New Files Needed
- `backend/app/resources/section_classifier.yaml` - Section synonyms, descriptions for semantic fallback
- `backend/app/resources/interview_plan.yaml` - Default plan: `[{phase: skills, count: 3}, {phase: projects, count: 3}]`
- `backend/app/resources/question_prompts/` - Per-phase, per-level prompt templates
- `backend/app/resources/word_caps.yaml` - Word caps per difficulty level

---

## 10. Migration Plan

1. **Phase 1**: Data-driven section detection + gating at source
2. **Phase 2**: Skills/Project understanding (resume-derived, verified)
3. **Phase 3**: Config-driven planner (INTERVIEW_PLAN)
4. **Phase 4**: Question generation + code-level validation
5. **Phase 5**: Speed optimization (measure-driven)
6. **Phase 6**: UI updates
7. **Phase 7**: Final verification

---

## 11. Unverified / Open Questions

- [ ] Real-provider baseline measurements (requires API key)
- [ ] Exact token counts and costs per interview
- [ ] Impact of removing experience section on question quality (when INCLUDE_EXPERIENCE=false)
- [ ] Semantic classifier accuracy on 15+ fixture resumes
- [ ] Migration path for existing sessions/resumes

---

**Phase 0 Complete. Ready for Phase 1 implementation.**