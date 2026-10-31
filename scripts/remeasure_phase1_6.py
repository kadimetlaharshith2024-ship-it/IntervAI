#!/usr/bin/env python3
"""
Phase 1.6 Verification & Measurement Suite
Executes:
- 20 fresh Level 5 question generation calls with real Gemini model
- 20 fresh Level 1-4 question generation calls (5 L1, 5 L2, 5 L3, 5 L4) with real Gemini model

Measures:
- Per-stage latency distribution (db_preload, retrieval, rerank, context_assembly, llm_call_1, llm_call_2, llm_total, validation, total)
- Attempts per question distribution
- Rejection codes encountered
- Backup pool usage rate
"""

import os
import sys
import time
import json
from uuid import UUID
from collections import Counter
from typing import Dict, Any, List

# Ensure backend modules are importable
current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.abspath(os.path.join(current_dir, ".."))
backend_dir = os.path.join(project_root, "backend")

if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

import dotenv
dotenv.load_dotenv(os.path.join(backend_dir, ".env"))

from app.core.database import SessionLocal
from app.models.resume import Resume
from app.models.interview import InterviewSession, InterviewQuestion
from app.models.rag import RetrievalTrace
from app.services.session_service import session_service
from app.services.adaptive_selection_service import adaptive_selection_service


def calculate_percentile(values: List[float], p: float) -> float:
    if not values:
        return 0.0
    sorted_v = sorted(values)
    n = len(sorted_v)
    idx = int(round((p / 100.0) * (n - 1)))
    return sorted_v[min(idx, n - 1)]


def run_call(db, resume_id: UUID, user_id: UUID, target_diff: int, call_idx: int, label: str) -> Dict[str, Any]:
    print(f"\n--- [{label} #{call_idx + 1}/20] Target Difficulty: L{target_diff} ---")
    t0 = time.time()
    
    # 1. Create fresh session
    sess = session_service.create_session(
        resume_id=resume_id,
        db=db,
        initial_difficulty=target_diff,
        user_id=user_id
    )
    
    # Check backup pool size
    pool = (sess.session_state or {}).get("backup_pool") or []
    initial_pool_size = len(pool)
    
    # 2. Select and generate next question
    res = session_service.select_and_generate_next_question(sess.id, db)
    elapsed_wall = time.time() - t0
    
    # 3. Retrieve latest trace for this session
    trace = (
        db.query(RetrievalTrace)
        .filter(RetrievalTrace.resume_id == resume_id)
        .order_by(RetrievalTrace.created_at.desc())
        .first()
    )
    
    # Check if backup pool was used
    final_pool = (sess.session_state or {}).get("backup_pool") or []
    backup_used = False
    if res.selection and res.selection.strategy and "BACKUP" in str(res.selection.strategy).upper():
        backup_used = True
    elif initial_pool_size > len(final_pool):
        backup_used = True

    lat = {}
    val = {}
    trace_id = None
    if trace:
        trace_id = trace.trace_id
        lat = dict(trace.latencies_ms or {})
        val = dict(trace.validation_result or {})
    
    # Extract stage latencies
    db_preload = lat.get("db_preload", lat.get("db_preload_ms", 0.0))
    retrieval = lat.get("retrieval", lat.get("retrieval_ms", 0.0))
    rerank = lat.get("rerank", lat.get("rerank_ms", 0.0))
    context = lat.get("context_assembly", lat.get("context_assembly_ms", 0.0))
    llm_c1 = lat.get("llm_call_1", 0.0)
    llm_c2 = lat.get("llm_call_2", 0.0)
    llm_total = lat.get("llm_ms", llm_c1 + llm_c2)
    validation = lat.get("validation", lat.get("validation_ms", 0.0))
    total_trace = lat.get("total", lat.get("total_ms", elapsed_wall * 1000.0))

    # Attempts: if llm_c2 > 0, 2 calls were made; else 1 call
    attempts = 2 if llm_c2 > 0.0 else 1
    
    rejection_reason = val.get("final_reason")
    rejection_code = None
    if val.get("status") != "ACCEPTED" or "REJECTED" in str(rejection_reason):
        if "does not match the question's main technical focus" in str(rejection_reason):
            rejection_code = "TARGET_ENTITY_FOCUS_MISMATCH"
        elif "SEMANTIC_DUPLICATE" in str(rejection_reason) or "duplicate" in str(rejection_reason).lower():
            rejection_code = "SEMANTIC_DUPLICATE"
        elif "difficulty requirement" in str(rejection_reason).lower():
            rejection_code = "DIFFICULTY_MISMATCH"
        elif "INSUFFICIENT_EVIDENCE" in str(val.get("status")):
            rejection_code = "INSUFFICIENT_EVIDENCE"
        else:
            rejection_code = "OTHER_REJECTION"

    record = {
        "label": label,
        "call_index": call_idx + 1,
        "target_difficulty": target_diff,
        "session_id": str(sess.id),
        "trace_id": trace_id,
        "status": res.status,
        "category": res.category,
        "assessed_difficulty": res.difficulty,
        "question_text": (res.question_text or "")[:120],
        "backup_pool_used": backup_used,
        "initial_pool_size": initial_pool_size,
        "final_pool_size": len(final_pool),
        "attempts": attempts,
        "rejection_code": rejection_code,
        "rejection_reason": rejection_reason,
        "latencies_ms": {
            "db_preload": db_preload,
            "retrieval": retrieval,
            "rerank": rerank,
            "context_assembly": context,
            "llm_call_1": llm_c1,
            "llm_call_2": llm_c2,
            "llm_total": llm_total,
            "validation": validation,
            "total": total_trace,
            "wall_clock_s": round(elapsed_wall, 2),
        }
    }
    
    print(f"Result: {res.status} | Attempts: {attempts} | Total: {total_trace:.1f}ms (LLM: {llm_total:.1f}ms) | Backup Used: {backup_used}")
    if res.question_text:
        print(f"Question: {res.question_text[:90]}...")
    if rejection_code:
        print(f"Rejection Code: {rejection_code}")
    
    return record


def compute_metrics_table(records: List[Dict[str, Any]], group_name: str) -> Dict[str, Any]:
    stages = ["db_preload", "retrieval", "rerank", "context_assembly", "llm_call_1", "llm_call_2", "llm_total", "validation", "total"]
    table = {}
    for st in stages:
        vals = [r["latencies_ms"][st] for r in records if st in r["latencies_ms"]]
        mean_v = sum(vals) / len(vals) if vals else 0.0
        p50_v = calculate_percentile(vals, 50.0)
        p95_v = calculate_percentile(vals, 95.0)
        table[st] = {
            "mean": round(mean_v, 1),
            "p50": round(p50_v, 1),
            "p95": round(p95_v, 1),
        }
    
    attempts_counter = Counter(r["attempts"] for r in records)
    rejections_counter = Counter(r["rejection_code"] for r in records if r["rejection_code"])
    backup_usage_count = sum(1 for r in records if r["backup_pool_used"])
    
    return {
        "group": group_name,
        "sample_count": len(records),
        "latency_table_ms": table,
        "attempts_distribution": dict(attempts_counter),
        "rejection_codes": dict(rejections_counter),
        "backup_pool_usage_count": backup_usage_count,
        "backup_pool_usage_percent": round((backup_usage_count / len(records)) * 100, 1) if records else 0.0,
    }


def main():
    print("=" * 70)
    print("Phase 1.6 Re-measurement: 20 Fresh L5 & 20 Fresh L1-L4 Real Gemini Calls")
    print("=" * 70)
    
    db = SessionLocal()
    resume_id = UUID("6500bc59-a9b8-414b-927c-3456350997be")
    r = db.query(Resume).filter(Resume.id == resume_id).first()
    if not r:
        print("Error: Candidate resume not found.")
        sys.exit(1)
    user_id = r.user_id

    results_file = os.path.join(current_dir, "remeasure_phase1_6_results.json")
    all_records = []
    
    # 1. 20 Fresh Level 5 Calls
    print("\n>>> EXECUTING 20 FRESH LEVEL 5 CALLS <<<")
    l5_records = []
    for i in range(20):
        rec = run_call(db, resume_id, user_id, target_diff=5, call_idx=i, label="L5")
        l5_records.append(rec)
        all_records.append(rec)
        with open(results_file, "w") as f:
            json.dump(all_records, f, indent=2)
        # 2.5s pacing between calls
        time.sleep(2.5)

    # 2. 20 Fresh Level 1-4 Calls (5 L1, 5 L2, 5 L3, 5 L4)
    print("\n>>> EXECUTING 20 FRESH LEVEL 1-4 CALLS (5 L1, 5 L2, 5 L3, 5 L4) <<<")
    l1_4_records = []
    diff_schedule = [1]*5 + [2]*5 + [3]*5 + [4]*5
    for i, target_diff in enumerate(diff_schedule):
        rec = run_call(db, resume_id, user_id, target_diff=target_diff, call_idx=i, label=f"L{target_diff}")
        l1_4_records.append(rec)
        all_records.append(rec)
        with open(results_file, "w") as f:
            json.dump(all_records, f, indent=2)
        time.sleep(2.5)

    db.close()

    l5_summary = compute_metrics_table(l5_records, "Level 5 (20 Calls)")
    l1_4_summary = compute_metrics_table(l1_4_records, "Level 1-4 (20 Calls)")

    final_output = {
        "completed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "level_5": l5_summary,
        "level_1_to_4": l1_4_summary,
        "records": all_records,
    }

    summary_file = os.path.join(current_dir, "remeasure_phase1_6_summary.json")
    with open(summary_file, "w") as f:
        json.dump(final_output, f, indent=2)

    print("\n" + "=" * 70)
    print("PHASE 1.6 FINAL RE-MEASUREMENT SUMMARY REPORT")
    print("=" * 70)
    print(json.dumps({
        "level_5": l5_summary,
        "level_1_to_4": l1_4_summary,
    }, indent=2))
    print(f"\nSaved raw records to: {results_file}")
    print(f"Saved summary report to: {summary_file}")


if __name__ == "__main__":
    main()
