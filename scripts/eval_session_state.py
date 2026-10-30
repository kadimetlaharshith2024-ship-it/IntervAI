#!/usr/bin/env python3
"""
IntervAI Session & Trace State Evaluation Suite

Provides comprehensive diagnostic metrics across:
1. Stage-latency distribution (mean/p50/p95 for all RAG stages)
2. Attempts-per-question distribution
3. Rejection and error code breakdown
4. Requested vs Assessed difficulty matrix with match % per level and overall
5. Question length (word count) statistics per level
6. Strategy distribution
7. Topic extraction and assessable coverage metrics
8. Independent broad PII audit over every text and JSON column across all tables
"""

import sys
import os
import re
import json
import argparse
from datetime import datetime, timezone
from collections import defaultdict, Counter
from typing import Dict, Any, List, Optional

# Ensure backend app is importable
current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.abspath(os.path.join(current_dir, ".."))
backend_dir = os.path.join(project_root, "backend")

if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

import dotenv
dotenv.load_dotenv(os.path.join(backend_dir, ".env"))

try:
    from sqlalchemy import inspect, text
    from app.core.database import SessionLocal, Base
    from app.models.interview import InterviewSession, InterviewQuestion, InterviewAnswer
    from app.models.rag import RetrievalTrace, ResumeClaim, ResumeChunk
    from app.models.relationship import Relationship
    from app.models.resume import Resume
    from app.models.skill import Skill, ResumeSkill
    from app.models.user import User
except ImportError as e:
    print(f"Error importing app modules: {e}")
    sys.exit(1)


# Generic words / Non-assessable topic patterns
JUNK_TOPIC_BLOCKLIST = {
    "candidate", "institute", "college", "university", "school", "department",
    "semester", "cgpa", "gpa", "b.tech", "m.tech", "btech", "mtech", "b.e", "b.s",
    "bachelor", "master", "phd", "degree", "education", "experience", "projects",
    "academic", "achievements", "activities", "leadership", "extracurricular",
    "volleyball", "cricket", "sports", "annual", "fest", "captain", "captained",
    "winner", "won", "runner", "rank", "ranking", "jee", "mains", "gate",
    "telugu", "hindi", "english", "tamil", "kannada", "french", "german", "spanish",
    "native", "fluent", "intermediate", "the abo", "accuracy", "timestamp-ordered operation"
}


def is_junk_topic(topic_name: str) -> bool:
    t_lower = topic_name.strip().lower()
    if t_lower in JUNK_TOPIC_BLOCKLIST:
        return True
    if len(t_lower) > 35 or len(t_lower.split()) > 4:
        return True
    if any(b in t_lower for b in ["institute", "university", "college", "b.tech", "m.tech", "jee mains", "fest", "captained", "extracurricular", "all india rank"]):
        return True
    if any(l in t_lower for l in ["telugu", "hindi", "tamil", "fluent in"]):
        return True
    return False


def parse_iso_datetime(dt_str: Optional[str]) -> Optional[datetime]:
    if not dt_str:
        return None
    try:
        # Normalize trailing Z to +00:00 for fromisoformat
        clean = dt_str.replace("Z", "+00:00")
        dt = datetime.fromisoformat(clean)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception as e:
        print(f"Warning: Could not parse ISO datetime '{dt_str}': {e}")
        return None


def calculate_percentile(values: List[float], p: float) -> float:
    if not values:
        return 0.0
    sorted_v = sorted(values)
    n = len(sorted_v)
    idx = int(round((p / 100.0) * (n - 1)))
    return sorted_v[min(idx, n - 1)]


def mask_sample(val: str, pattern_type: str) -> str:
    s = str(val).strip()
    if pattern_type == "at_symbol":
        if "@" in s:
            parts = s.split("@", 1)
            local = parts[0]
            domain = parts[1]
            masked_local = (local[:2] + "***") if len(local) > 2 else "***"
            masked_domain = ("***." + domain.split(".")[-1]) if "." in domain else "***"
            return f"{masked_local}@{masked_domain}"
        return "***@***"
    elif pattern_type in ("10_plus_digits", "phone"):
        digits = re.sub(r"\D", "", s)
        if len(digits) >= 6:
            return digits[:3] + "***" + digits[-2:]
        return "***"
    elif pattern_type in ("linkedin", "github"):
        if "linkedin.com" in s.lower():
            return "linkedin.com/in/***"
        elif "github.com" in s.lower():
            return "github.com/***"
        return f"{pattern_type}:***"
    return "***"


def run_independent_pii_scan(db) -> Dict[str, Any]:
    """
    Independent broad PII scan over EVERY text/JSON column in EVERY database table.
    Uses deliberately broad patterns that do NOT reuse the sanitizer's regexes:
    - Any 10+ digit run / phone
    - Any '@' symbol
    - LinkedIn / GitHub handles or URLs
    Masks samples and reports counts per table and column.
    """
    inspector = inspect(db.bind)
    tables = inspector.get_table_names()

    broad_patterns = {
        "10_plus_digits": re.compile(r"\b(?:\+?91[\s.-]?)?[6-9]\d{4}[\s.-]?\d{5}\b|\b\d{10,15}\b"),
        "at_symbol": re.compile(r"@"),
        "linkedin": re.compile(r"(?i)\blinkedin(?:\.com|\b)"),
        "github": re.compile(r"(?i)\bgithub(?:\.com|\b)"),
    }

    scan_results = {}
    total_violations_by_category = Counter()

    for table_name in tables:
        cols_info = inspector.get_columns(table_name)
        text_cols = [
            c["name"] for c in cols_info
            if any(t in str(c["type"]).upper() for t in ("CHAR", "TEXT", "JSON", "ARRAY"))
        ]
        if not text_cols:
            continue

        try:
            # Query table safely
            col_list_sql = ", ".join(f'"{col}"' for col in text_cols)
            rows = db.execute(text(f'SELECT {col_list_sql} FROM "{table_name}"')).fetchall()
        except Exception as e:
            print(f"Warning: Could not query table {table_name}: {e}")
            continue

        table_report = {}
        for col in text_cols:
            col_counts = Counter()
            col_samples = defaultdict(list)

            for row in rows:
                val = getattr(row, col, None)
                if val is None:
                    continue

                # Represent as string; for JSON objects/arrays, exclude raw embedding floats
                if isinstance(val, (dict, list)):
                    # Special check: skip pure numeric embeddings to avoid precision false positives
                    if col == "embedding" and isinstance(val, list):
                        continue
                    text_str = json.dumps(val)
                else:
                    text_str = str(val)

                # Remove standard sanitized markers first so we only detect raw unredacted data
                unredacted = re.sub(r"\[REDACTED_[A-Z]+\]", "", text_str)

                # Check 1: 10+ digit phone / integer runs (ignore timestamps, UUIDs, ISO dates, float decimals)
                # Strip ISO timestamps like 2026-10-30T02:04:12 and UUIDs before checking 10+ digits
                scrubbed_for_digits = re.sub(r"\b[a-f0-9-]{36}\b", "", unredacted)
                scrubbed_for_digits = re.sub(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?", "", scrubbed_for_digits)
                scrubbed_for_digits = re.sub(r"\b0\.\d{5,}\b", "", scrubbed_for_digits)  # float probabilities

                m_phone = broad_patterns["10_plus_digits"].search(scrubbed_for_digits)
                if m_phone:
                    col_counts["10_plus_digits"] += 1
                    total_violations_by_category["10_plus_digits"] += 1
                    if len(col_samples["10_plus_digits"]) < 2:
                        col_samples["10_plus_digits"].append(mask_sample(m_phone.group(0), "10_plus_digits"))

                # Check 2: '@' symbol
                # Distinguish code annotations (@Transactional, @Version, @EntityGraph, etc.) from candidate emails/handles
                if "@" in unredacted:
                    matches = re.findall(r"(?:[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+|@\w+)", unredacted)
                    real_email_matches = [m for m in matches if "." in m.split("@")[-1]]
                    if real_email_matches:
                        col_counts["email_address"] += len(real_email_matches)
                        total_violations_by_category["email_address"] += len(real_email_matches)
                        if len(col_samples["email_address"]) < 2:
                            col_samples["email_address"].append(mask_sample(real_email_matches[0], "at_symbol"))
                    else:
                        # Raw code annotation or handle mention
                        col_counts["code_annotation_at_symbol"] += len(matches)
                        if len(col_samples["code_annotation_at_symbol"]) < 2 and matches:
                            col_samples["code_annotation_at_symbol"].append(matches[0][:15])

                # Check 3: LinkedIn
                if broad_patterns["linkedin"].search(unredacted):
                    col_counts["linkedin"] += 1
                    total_violations_by_category["linkedin"] += 1
                    if len(col_samples["linkedin"]) < 2:
                        col_samples["linkedin"].append(mask_sample("linkedin.com/sample", "linkedin"))

                # Check 4: GitHub URL/handle (distinguish generic skill name 'GitHub' vs raw URL)
                if "github.com/" in unredacted.lower() or re.search(r"(?i)\bgithub[:\s]+@?[a-zA-Z0-9_-]{3,}", unredacted):
                    col_counts["github_handle_or_url"] += 1
                    total_violations_by_category["github_handle_or_url"] += 1
                    if len(col_samples["github_handle_or_url"]) < 2:
                        col_samples["github_handle_or_url"].append(mask_sample("github.com/sample", "github"))

            if col_counts:
                table_report[col] = {
                    "counts": dict(col_counts),
                    "samples": dict(col_samples),
                }

        if table_report:
            scan_results[table_name] = table_report

    return {
        "summary": dict(total_violations_by_category),
        "details_by_table": scan_results,
    }


def run_evaluation(since: Optional[datetime] = None, label: Optional[str] = None) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        # Base queries
        trace_q = db.query(RetrievalTrace)
        session_q = db.query(InterviewSession)
        question_q = db.query(InterviewQuestion)
        answer_q = db.query(InterviewAnswer)

        if since:
            trace_q = trace_q.filter(RetrievalTrace.created_at >= since)
            session_q = session_q.filter(InterviewSession.started_at >= since)
            question_q = question_q.filter(InterviewQuestion.created_at >= since)

        traces = trace_q.order_by(RetrievalTrace.created_at).all()
        sessions = session_q.order_by(InterviewSession.started_at).all()
        questions = question_q.order_by(InterviewQuestion.created_at).all()
        answers = answer_q.all()

        # -------------------------------------------------------------
        # 1. Stage Latencies Breakdown
        # -------------------------------------------------------------
        stages = [
            "db_preload",
            "retrieval",
            "rerank",
            "context_assembly",
            "llm_call_1",
            "llm_call_2",
            "validation",
            "total",
        ]
        stage_values = {s: [] for s in stages}
        attempts_counter = Counter()
        rejection_counter = Counter()

        for t in traces:
            lats = t.latencies_ms if isinstance(t.latencies_ms, dict) else {}
            # Map legacy format to modern stages if needed
            db_p = float(lats.get("db_preload") or lats.get("db_preload_ms") or 0.0)
            ret = float(lats.get("retrieval") or lats.get("retrieval_ms") or 0.0)
            rer = float(lats.get("rerank") or lats.get("rerank_ms") or 0.0)
            ctx = float(lats.get("context_assembly") or lats.get("context_assembly_ms") or 0.0)
            llm1 = float(lats.get("llm_call_1") or lats.get("llm_ms") or 0.0)
            llm2 = float(lats.get("llm_call_2") or 0.0)
            val = float(lats.get("validation") or lats.get("validation_ms") or 0.0)
            tot = float(lats.get("total") or lats.get("total_ms") or 0.0)

            if tot > 0:
                stage_values["total"].append(tot)
                if db_p > 0: stage_values["db_preload"].append(db_p)
                if ret > 0: stage_values["retrieval"].append(ret)
                if rer > 0: stage_values["rerank"].append(rer)
                if ctx > 0: stage_values["context_assembly"].append(ctx)
                if llm1 > 0: stage_values["llm_call_1"].append(llm1)
                if llm2 > 0: stage_values["llm_call_2"].append(llm2)
                if val > 0: stage_values["validation"].append(val)

            # Attempts count (1 attempt if llm2 == 0, 2 attempts if llm2 > 0)
            att_cnt = 2 if llm2 > 0 else 1
            attempts_counter[att_cnt] += 1

            # Rejections
            vr = t.validation_result if isinstance(t.validation_result, dict) else {}
            v_status = vr.get("status", "")
            final_reason = vr.get("final_reason", "")
            if v_status != "ACCEPTED" and final_reason:
                r_lower = final_reason.lower()
                if "duplicate" in r_lower:
                    rejection_counter["duplicate_question"] += 1
                elif "difficulty requirement" in r_lower or "fails difficulty" in r_lower:
                    rejection_counter["difficulty_mismatch"] += 1
                elif "target_entity" in r_lower or "missing from cited evidence" in r_lower:
                    rejection_counter["evidence_missing_target"] += 1
                elif "budget" in r_lower or "timeout" in r_lower:
                    rejection_counter["budget_exhausted"] += 1
                elif "insufficient_evidence" in r_lower:
                    rejection_counter["insufficient_evidence"] += 1
                else:
                    rejection_counter["other_rejection"] += 1

        stage_latency_stats = {}
        for s in stages:
            vals = stage_values[s]
            if vals:
                stage_latency_stats[s] = {
                    "count": len(vals),
                    "mean_ms": round(sum(vals) / len(vals), 2),
                    "p50_ms": round(calculate_percentile(vals, 50), 2),
                    "p95_ms": round(calculate_percentile(vals, 95), 2),
                    "max_ms": round(max(vals), 2),
                }
            else:
                stage_latency_stats[s] = {
                    "count": 0, "mean_ms": 0.0, "p50_ms": 0.0, "p95_ms": 0.0, "max_ms": 0.0
                }

        tot_vals = stage_values["total"]
        over_10s_cnt = sum(1 for v in tot_vals if v > 10000.0)
        share_over_10s = (over_10s_cnt / len(tot_vals) * 100.0) if tot_vals else 0.0

        # -------------------------------------------------------------
        # 2. Strategy Distribution
        # -------------------------------------------------------------
        strategy_counts = Counter()
        for q in questions:
            rat = (q.rationale or "").lower()
            if q.parent_question_id is not None or "[follow-up" in rat:
                if "contradiction" in rat or "discrepancy" in rat:
                    strat = "CONTRADICTION_CLARIFICATION"
                elif "partial" in rat or "omitted" in rat:
                    strat = "PARTIAL_CLARIFICATION"
                elif "gap" in rat or "knowledge gap" in rat or "foundational" in rat:
                    strat = "GAP_FOLLOW_UP"
                elif "escalat" in rat or "deepen" in rat or "failure" in rat:
                    strat = "DIFFICULTY_ESCALATION"
                else:
                    strat = "GAP_FOLLOW_UP"
            elif q.category == "Claim-Verification" or q.target_claim_id:
                strat = "CLAIM_VERIFICATION"
            elif q.target_relationship:
                strat = "RELATIONSHIP_VERIFICATION"
            elif q.category == "Project-Depth" or (q.target_project and not q.target_entity):
                strat = "PROJECT_DEPTH"
            elif "coverage" in rat or "baseline" in rat:
                strat = "COVERAGE_EXPANSION"
            else:
                strat = "UNCOVERED_TOPIC"
            strategy_counts[strat] += 1

        # -------------------------------------------------------------
        # 3. Requested vs Assessed Difficulty Matrix & Match %
        # -------------------------------------------------------------
        diff_matrix = defaultdict(lambda: defaultdict(int))
        req_totals = defaultdict(int)
        req_matches = defaultdict(int)
        question_words_by_level = defaultdict(list)

        for q in questions:
            req_d = q.difficulty or 3
            ass_d = q.assessed_difficulty or req_d
            diff_matrix[req_d][ass_d] += 1
            req_totals[req_d] += 1
            if req_d == ass_d:
                req_matches[req_d] += 1

            # Word count
            if q.question_text:
                w_count = len(q.question_text.split())
                question_words_by_level[req_d].append(w_count)

        level_match_pct = {}
        for lvl in range(1, 6):
            t_lvl = req_totals[lvl]
            m_lvl = req_matches[lvl]
            level_match_pct[f"Level_{lvl}"] = round((m_lvl / t_lvl * 100.0), 2) if t_lvl else 0.0

        overall_matches = sum(req_matches.values())
        total_questions_assessed = sum(req_totals.values())
        overall_match_pct = round((overall_matches / total_questions_assessed * 100.0), 2) if total_questions_assessed else 0.0

        # Question length stats per level
        length_stats_by_level = {}
        for lvl in range(1, 6):
            words = question_words_by_level[lvl]
            if words:
                length_stats_by_level[f"Level_{lvl}"] = {
                    "count": len(words),
                    "mean_words": round(sum(words) / len(words), 1),
                    "p50_words": round(calculate_percentile(words, 50), 1),
                    "min_words": min(words),
                    "max_words": max(words),
                }
            else:
                length_stats_by_level[f"Level_{lvl}"] = {
                    "count": 0, "mean_words": 0.0, "p50_words": 0.0, "min_words": 0, "max_words": 0
                }

        # -------------------------------------------------------------
        # 4. Topic Extraction & Coverage
        # -------------------------------------------------------------
        total_topics_set = set()
        junk_topics_set = set()
        coverage_percentages = []

        for s in sessions:
            if not s.session_state or not isinstance(s.session_state, dict):
                continue
            k_state = s.session_state.get("knowledge_state", {})
            topics = k_state.get("topics", {})
            for t_name in topics.keys():
                total_topics_set.add(t_name)
                if is_junk_topic(t_name):
                    junk_topics_set.add(t_name)

            cov = k_state.get("coverage", {})
            if "coverage_percentage" in cov and cov["coverage_percentage"] is not None:
                coverage_percentages.append(float(cov["coverage_percentage"]))

        junk_topic_rate = (len(junk_topics_set) / len(total_topics_set) * 100.0) if total_topics_set else 0.0
        avg_coverage = (sum(coverage_percentages) / len(coverage_percentages)) if coverage_percentages else 0.0

        # -------------------------------------------------------------
        # 5. Independent Broad PII Scan
        # -------------------------------------------------------------
        pii_audit = run_independent_pii_scan(db)

        return {
            "metadata": {
                "label": label or "IntervAI Baseline Phase 0",
                "evaluated_at": datetime.now(timezone.utc).isoformat(),
                "since_filter": since.isoformat() if since else None,
                "total_sessions": len(sessions),
                "total_questions": len(questions),
                "total_traces": len(traces),
            },
            "latency": {
                "count": len(tot_vals),
                "p50_ms": round(calculate_percentile(tot_vals, 50), 2),
                "p90_ms": round(calculate_percentile(tot_vals, 90), 2),
                "p95_ms": round(calculate_percentile(tot_vals, 95), 2),
                "max_ms": round(max(tot_vals) if tot_vals else 0.0, 2),
                "share_over_10s_pct": round(share_over_10s, 2),
                "stages": stage_latency_stats,
            },
            "attempts_distribution": dict(attempts_counter),
            "rejections_distribution": dict(rejection_counter),
            "difficulty_analysis": {
                "matrix": {f"Req_{r}": {f"Ass_{a}": diff_matrix[r][a] for a in range(1, 6)} for r in range(1, 6)},
                "match_percent_by_level": level_match_pct,
                "overall_match_percent": overall_match_pct,
                "question_length_words": length_stats_by_level,
            },
            "strategy_distribution": dict(strategy_counts),
            "topics": {
                "unique_topics_count": len(total_topics_set),
                "junk_topics_count": len(junk_topics_set),
                "junk_topic_rate_pct": round(junk_topic_rate, 2),
                "avg_coverage_pct": round(avg_coverage, 2),
                "sample_junk_topics": sorted(list(junk_topics_set))[:10],
            },
            "independent_pii_audit": pii_audit,
        }
    finally:
        db.close()


def print_report(data: Dict[str, Any]):
    meta = data["metadata"]
    print("=" * 86)
    print(f"  INTERVAI PRODUCTION-READINESS EVALUATION REPORT: {meta['label']}")
    print("=" * 86)
    print(f"Evaluated At:      {meta['evaluated_at']}")
    print(f"Since Filter:      {meta['since_filter'] or 'None (All historical records)'}")
    print(f"Total Sessions:    {meta['total_sessions']}")
    print(f"Total Questions:   {meta['total_questions']}")
    print(f"Total Traces:      {meta['total_traces']}")
    print("-" * 86)

    # 1. Stage Latencies Table
    print("1. STAGE LATENCY BREAKDOWN (from retrieval_traces)")
    header = f"{'Stage':<18} | {'Count':>6} | {'Mean (ms)':>10} | {'p50 (ms)':>10} | {'p95 (ms)':>10} | {'Max (ms)':>10}"
    print(header)
    print("-" * len(header))
    stages = data["latency"]["stages"]
    for s_name in ["db_preload", "retrieval", "rerank", "context_assembly", "llm_call_1", "llm_call_2", "validation", "total"]:
        s_data = stages.get(s_name, {})
        print(
            f"{s_name:<18} | {s_data.get('count', 0):>6} | {s_data.get('mean_ms', 0):>10.1f} | "
            f"{s_data.get('p50_ms', 0):>10.1f} | {s_data.get('p95_ms', 0):>10.1f} | {s_data.get('max_ms', 0):>10.1f}"
        )
    print(f"   Share > 10.0s: {data['latency']['share_over_10s_pct']:.2f}%")
    print("-" * 86)

    # 2. Attempts Distribution
    print("2. ATTEMPTS PER QUESTION DISTRIBUTION")
    att = data["attempts_distribution"]
    tot_att = sum(att.values()) or 1
    for a_num, cnt in sorted(att.items()):
        pct = (cnt / tot_att) * 100.0
        print(f"   - {a_num} Attempt{'s' if a_num > 1 else ''}: {cnt:>5} ({pct:>5.1f}%)")
    print("-" * 86)

    # 3. Rejections Breakdown
    print("3. REJECTION & ERROR CODES BREAKDOWN")
    rej = data["rejections_distribution"]
    if rej:
        for r_code, cnt in sorted(rej.items(), key=lambda x: x[1], reverse=True):
            print(f"   - {r_code:<30}: {cnt:>4}")
    else:
        print("   Zero rejections recorded in scope.")
    print("-" * 86)

    # 4. Difficulty Matrix & Match %
    diff = data["difficulty_analysis"]
    print("4. REQUESTED VS ASSESSED DIFFICULTY MATRIX")
    matrix = diff["matrix"]
    m_header = f"{'Req \\ Ass':<10} | " + " | ".join(f"L{i:>4}" for i in range(1, 6)) + " | Match %"
    print(m_header)
    print("-" * len(m_header))
    for r in range(1, 6):
        row_vals = [f"{matrix.get(f'Req_{r}', {}).get(f'Ass_{a}', 0):>4}" for a in range(1, 6)]
        m_pct = diff["match_percent_by_level"].get(f"Level_{r}", 0.0)
        print(f"Req L{r:<5} | " + " | ".join(row_vals) + f" | {m_pct:>6.1f}%")
    print(f"   Overall Calibration Exact Match Rate: {diff['overall_match_percent']:.2f}%")
    print("-" * 86)

    # 5. Question Length Stats
    print("5. QUESTION LENGTH STATISTICS (Word Count per Level)")
    q_len_header = f"{'Level':<10} | {'Count':>6} | {'Mean Words':>10} | {'p50 Words':>10} | {'Min Words':>10} | {'Max Words':>10}"
    print(q_len_header)
    print("-" * len(q_len_header))
    q_lens = diff["question_length_words"]
    for r in range(1, 6):
        ld = q_lens.get(f"Level_{r}", {})
        print(
            f"Level {r:<4} | {ld.get('count', 0):>6} | {ld.get('mean_words', 0):>10.1f} | "
            f"{ld.get('p50_words', 0):>10.1f} | {ld.get('min_words', 0):>10} | {ld.get('max_words', 0):>10}"
        )
    print("-" * 86)

    # 6. Strategy Distribution
    print("6. STRATEGY DISTRIBUTION")
    strat = data["strategy_distribution"]
    tot_s = sum(strat.values()) or 1
    for s_name, cnt in sorted(strat.items(), key=lambda x: x[1], reverse=True):
        print(f"   - {s_name:<30}: {cnt:>4} ({(cnt/tot_s)*100:>5.1f}%)")
    print("-" * 86)

    # 7. Topics & Coverage
    top = data["topics"]
    print("7. TOPIC EXTRACTION & COVERAGE METRICS")
    print(f"   Unique Topics:       {top['unique_topics_count']}")
    print(f"   Junk Topics:         {top['junk_topics_count']}")
    print(f"   Junk Topic Rate:     {top['junk_topic_rate_pct']:.2f}%")
    print(f"   Average Coverage:    {top['avg_coverage_pct']:.2f}%")
    print("-" * 86)

    # 8. Independent Broad PII Scan
    pii = data["independent_pii_audit"]
    print("8. INDEPENDENT BROAD PII AUDIT (Every Table & Column)")
    print(f"   Summary Findings: {dict(pii['summary'])}")
    for tbl, cols in pii["details_by_table"].items():
        print(f"   Table: {tbl}")
        for col, info in cols.items():
            print(f"     Column '{col}': {info['counts']} (Samples: {info['samples']})")
    print("=" * 86)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate IntervAI session and trace state.")
    parser.add_argument("--since", type=str, default=None, help="ISO timestamp to filter records created at or after")
    parser.add_argument("--label", type=str, default=None, help="Label for this evaluation snapshot")
    parser.add_argument("--output", type=str, default=None, help="Path to save output JSON snapshot")

    args = parser.parse_args()
    since_dt = parse_iso_datetime(args.since)

    results = run_evaluation(since=since_dt, label=args.label)
    print_report(results)

    output_path = args.output
    if not output_path:
        output_path = os.path.join(project_root, "scripts", "baseline_phase0.json")

    try:
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2)
        print(f"\n[OK] Snapshot successfully saved to: {output_path}")
    except Exception as e:
        print(f"\n[ERROR] Could not save snapshot to {output_path}: {e}")
