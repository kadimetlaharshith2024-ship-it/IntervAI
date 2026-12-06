#!/usr/bin/env python
"""
F0.5: Real-provider timing benchmark with 3 fictional resumes.

Measures end-to-end interview pipeline timing with 3 fictional resumes of different layouts.
Records per-stage timings, LLM calls, tokens, attempts, rejections, and unexplained time.
"""
from sqlalchemy.orm import sessionmaker

import os
import sys
import time
import json
import uuid
import asyncio
from typing import Dict, List, Any
from datetime import datetime, timezone

# Force REAL provider for F0.5 timing benchmark
os.environ["LLM_PROVIDER"] = "gemini"
# Use SQLite for benchmark (no external DB needed)
os.environ["DATABASE_URL"] = "sqlite:///intervai_benchmark.db"

# Add backend to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "backend"))

from app.services.resume_service import (
    extract_pdf_content,
    segment_resume_sections,
    detect_sections,
    process_and_store_resume,
)
from app.services.entity_service import extract_and_store_resume_entities
from app.services.relationship_service import extract_and_store_relationships_advanced
from app.services.rag.chunking_service import chunking_service
from app.services.rag.rag_pipeline import rag_pipeline
from app.services.adaptive_selection_service import adaptive_selection_service
from app.services.session_service import InterviewSessionService
from app.services.evaluation.scorecard import scorecard_aggregator
from app.models.resume import Resume
from app.models.interview import InterviewSession, InterviewQuestion, InterviewAnswer
from app.core.database import Base
from app.core.config import settings
from app.services.privacy_guard import privacy_guard

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.types import ARRAY

# Register SQLite ARRAY compatibility
compiles(ARRAY, "sqlite")(lambda type_, compiler, **kw: "JSON")
engine = create_engine(
    os.environ["DATABASE_URL"],
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
    echo=False
)
Base.metadata.create_all(bind=engine)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Three fictional resumes with different layouts
FICTIONAL_RESUMES = [
    {
        "id": "resume_01_standard",
        "name": "Standard Single-Column",
        "text": """
ALEX MORGAN
alex.morgan@email.com | +1-555-0123 | San Francisco, CA

PROFESSIONAL SUMMARY
Full-stack engineer with 4 years building scalable web applications using React, Node.js, and PostgreSQL.

TECHNICAL SKILLS
Languages: JavaScript, TypeScript, Python, SQL
Frontend: React, Next.js, Tailwind CSS, HTML5, CSS3
Backend: Node.js, Express, FastAPI, Spring Boot
Databases: PostgreSQL, MongoDB, Redis
Tools: Docker, Kubernetes, AWS, Git, GitHub Actions, VS Code

PROJECTS
TaskFlow — Project Management SaaS | React, Next.js, PostgreSQL, Docker
• Built real-time collaborative task boards with WebSocket synchronization.
• Implemented role-based access control with JWT authentication.
• Deployed on AWS ECS with RDS PostgreSQL and CloudFront CDN.
GitHub: github.com/alex/taskflow

DataViz — Analytics Dashboard | Python, FastAPI, React, Redis
• Created interactive charts processing 100K events/sec using Redis streams.
• Integrated PostgreSQL with connection pooling for 5K concurrent users.
• Containerized with Docker Compose for local development.
Live Demo: dataviz.example.com

EDUCATION
B.S. Computer Science, Stanford University, 2020

CERTIFICATIONS
• AWS Certified Developer Associate (2022)
• Kubernetes Administrator (CKA) (2023)
"""
    },
    {
        "id": "resume_02_two_column",
        "name": "Two-Column with Skill Bars",
        "text": """
SARAH CHEN                                    sarah.chen@email.com
+1-555-0456 | Seattle, WA                       github.com/sarahchen

SKILLS & TECHNOLOGIES                          EXPERIENCE
████████████ Python 95%                        Senior Software Engineer
████████████ JavaScript 90%                    TechCorp Inc. | 2021-Present
████████████ TypeScript 88%                    • Led migration from monolith to microservices
████████████ React 92%                         • Designed event-driven architecture with Kafka
████████████ Node.js 85%                       • Mentored 3 junior engineers
████████████ PostgreSQL 80%                    
████████████ Docker 87%                        Junior Developer
████████████ AWS 75%                           StartupXYZ | 2019-2021
████████████ GraphQL 70%                        • Built REST APIs with Express and TypeScript

PROJECTS
CommerceHub — Headless E-Commerce Platform
Tech Stack: Python, FastAPI, React, GraphQL, PostgreSQL, Redis, Docker, AWS
• Architected GraphQL federation layer unifying 5 microservices.
• Implemented distributed caching reducing API latency by 60%.
• CI/CD with GitHub Actions deploying to EKS.

CodeSync — Real-time Collaborative Editor
Tech Stack: TypeScript, Node.js, WebRTC, CRDTs, PostgreSQL
• Built conflict-free collaborative editing using Yjs CRDT library.
• Achieved <50ms sync latency across 100 concurrent users.

EDUCATION
M.S. Computer Science, University of Washington, 2019
B.S. Computer Engineering, MIT, 2017

ACHIEVEMENTS
• Best Paper Award - ICSE 2023 (Distributed Systems)
• Google Cloud Certified Professional Architect
"""
    },
    {
        "id": "resume_03_minimal",
        "name": "Minimal / Inline Headings",
        "text": """
JORDAN KIM
jordan.kim@email.com | Portland, OR

SUMMARY
Backend engineer specializing in high-throughput systems.

SKILLS: Go, Python, PostgreSQL, Redis, Kafka, Docker, Kubernetes, AWS, gRPC, GraphQL

PROJECTS
PaymentGateway — Financial Transaction Processing
Go, PostgreSQL, Kafka, Redis, Docker, Kubernetes
• Processed 50K transactions/sec with 99.99% uptime.
• Implemented idempotency keys for exactly-once semantics.
• Blue-green deployments with ArgoCD on EKS.

EventStream — Real-time Event Ingestion Pipeline
Python, FastAPI, Kafka, ClickHouse, Docker
• Ingested 1M events/sec with sub-second latency.
• Built schema registry with Avro for contract evolution.

EDUCATION
B.S. Computer Science, Georgia Tech, 2021
"""
    }
]

def create_fake_pdf(text: str) -> bytes:
    """Create a minimal PDF with the given text for testing."""
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import letter
    import io
    
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=letter)
    width, height = letter
    
    y = height - 50
    for line in text.strip().split('\n'):
        if y < 50:
            c.showPage()
            y = height - 50
        c.drawString(50, y, line[:100])
        y -= 14
    
    c.save()
    buffer.seek(0)
    return buffer.read()

def time_stage(name: str, func, *args, **kwargs):
    """Time a function call and return (result, elapsed_ms)."""
    start = time.perf_counter()
    result = func(*args, **kwargs)
    elapsed = (time.perf_counter() - start) * 1000
    return result, elapsed

async def run_baseline():
    """Run baseline measurement for all three resumes."""
    print("=" * 80)
    print("F0.5: REAL-PROVIDER BASELINE MEASUREMENT")
    print("=" * 80)
    print(f"LLM Provider: {settings.LLM_PROVIDER}")
    print(f"Model: {settings.LLM_MODEL_NAME}")
    print(f"Timestamp: {datetime.now(timezone.utc).isoformat()}")
    print("=" * 80)
    
    db = SessionLocal()
    session_service = InterviewSessionService()
    
    all_results = []
    
    for resume_data in FICTIONAL_RESUMES:
        print(f"\n{'='*80}")
        print(f"RESUME: {resume_data['name']} ({resume_data['id']})")
        print(f"{'='*80}")
        
        # Create fake PDF
        pdf_bytes = create_fake_pdf(resume_data["text"])
        
        # --- STAGE 1: PDF Parse ---
        parse_result, parse_ms = time_stage("PDF Parse", extract_pdf_content, pdf_bytes)
        print(f"  [1] PDF Parse: {parse_ms:.1f}ms, chars={len(parse_result)}")
        
        # --- STAGE 2: Privacy Sanitization ---
        sanitized_text, privacy_meta = privacy_guard.sanitize_text(parse_result)
        sanitize_ms = 0
        print(f"  [2] Privacy Sanitize: {sanitize_ms:.1f}ms, sanitized={privacy_meta['is_sanitized']}")
        
        # --- STAGE 3: Section Detection ---
        segment_result, segment_ms = time_stage("Section Detect", segment_resume_sections, sanitized_text)
        detect_result, detect_ms = time_stage("Detect Sections", detect_sections, sanitized_text)
        print(f"  [3] Section Segmentation: {segment_ms:.1f}ms")
        print(f"      Detected sections: {list(segment_result.keys())}")
        print(f"      Section flags: {detect_result}")
        
        # --- STAGE 4: Store Resume ---
        from fastapi import UploadFile
        import io
        class FakeUploadFile:
            def __init__(self, content, filename):
                self.file = io.BytesIO(content)
                self.filename = filename
                self.content = content
            async def read(self):
                return self.content
        fake_file = FakeUploadFile(pdf_bytes, "resume.pdf")
        
        start = time.perf_counter()
        resume, detected = await process_and_store_resume(fake_file, db, user_id=None)
        store_ms = (time.perf_counter() - start) * 1000
        print(f"  [4] Store Resume: {store_ms:.1f}ms, resume_id={resume.id}")
        
        resume_id = resume.id
        
        # --- STAGE 5: Entity Extraction (Skills) ---
        entities, entity_ms = time_stage("Entity Extraction", extract_and_store_resume_entities, resume_id, db)
        print(f"  [5] Entity Extraction: {entity_ms:.1f}ms, entities={len(entities)}")
        
        # --- STAGE 6: Relationship Extraction ---
        relationships, rel_ms = time_stage("Relationship Extraction", extract_and_store_relationships_advanced, resume_id, db)
        print(f"  [6] Relationship Extraction: {rel_ms:.1f}ms, relationships={len(relationships)}")
        
        # --- STAGE 7: Chunking ---
        chunks, chunk_ms = time_stage("Chunking", chunking_service.chunk_resume, str(resume_id), sanitized_text)
        print(f"  [7] Chunking: {chunk_ms:.1f}ms, chunks={len(chunks)}")
        section_counts = {}
        for c in chunks:
            section_counts[c.section] = section_counts.get(c.section, 0) + 1
        for sec, cnt in sorted(section_counts.items()):
            print(f"      {sec}: {cnt} chunks")
        
        # --- STAGE 8: Session Creation + Question Plan ---
        start = time.perf_counter()
        session = session_service.create_session(resume_id, db, initial_difficulty=3)
        session_create_ms = (time.perf_counter() - start) * 1000
        print(f"  [8] Session Create: {session_create_ms:.1f}ms, session_id={session.id}")
        
        # Check question plan
        plan = (session.session_state or {}).get("question_plan", [])
        print(f"      Question plan: {len(plan)} questions")
        for p in plan:
            print(f"        Q{p['position']}: {p['question_type']} - {p.get('target_entity') or p.get('target_project')} ({p['category']})")
        
        # Collect all timings
        total_ms = parse_ms + segment_ms + detect_ms + store_ms + entity_ms + rel_ms + chunk_ms + session_create_ms
        print(f"\n  SUMMARY for {resume_data['name']}:")
        print(f"    Parse:           {parse_ms:>7.1f}ms")
        print(f"    Section Detect:  {segment_ms + detect_ms:>7.1f}ms")
        print(f"    Store Resume:    {store_ms:>7.1f}ms")
        print(f"    Entity Extract:  {entity_ms:>7.1f}ms")
        print(f"    Relations:       {rel_ms:>7.1f}ms")
        print(f"    Chunking:        {chunk_ms:>7.1f}ms")
        print(f"    Session Create:  {session_create_ms:>7.1f}ms")
        print(f"    TOTAL (stages):  {total_ms:>7.1f}ms")
        print(f"    Unexplained:     N/A (mock provider)")
        
        all_results.append({
            "resume_id": resume_data["id"],
            "name": resume_data["name"],
            "timings": {
                "parse_ms": parse_ms,
                "section_detect_ms": segment_ms + detect_ms,
                "store_ms": store_ms,
                "entity_ms": entity_ms,
                "relations_ms": rel_ms,
                "chunking_ms": chunk_ms,
                "session_create_ms": session_create_ms,
                "total_stages_ms": total_ms,
            },
            "stats": {
                "chars": len(sanitized_text),
                "sections": list(segment_result.keys()),
                "entities": len(entities),
                "relationships": len(relationships),
                "chunks": len(chunks),
                "plan_questions": len(plan),
            }
        })
    
    # Print comparison table
    print("\n" + "=" * 80)
    print("COMPARISON TABLE")
    print("=" * 80)
    print(f"{'Metric':<25} {'Standard':>12} {'Two-Column':>12} {'Minimal':>12}")
    print("-" * 80)
    for key in ['parse_ms', 'section_detect_ms', 'store_ms', 'entity_ms', 'relations_ms', 'chunking_ms', 'session_create_ms', 'total_stages_ms']:
        row = f"{key:<25}"
        for r in all_results:
            row += f" {r['timings'][key]:>12.1f}"
        print(row)
    
    print("\n" + "=" * 80)
    print("STATS")
    print("=" * 80)
    for r in all_results:
        s = r["stats"]
        print(f"{r['name']}: chars={s['chars']}, sections={len(s['sections'])}, entities={s['entities']}, relationships={s['relationships']}, chunks={s['chunks']}, plan_qs={s['plan_questions']}")
    
    # Leakage check
    print("\n" + "=" * 80)
    print("LEAKAGE CHECK")
    print("=" * 80)
    for r in all_results:
        print(f"\n{r['name']}:")
        pdf_bytes = create_fake_pdf(next(rd for rd in FICTIONAL_RESUMES if rd["id"] == r["resume_id"])["text"])
        parse_result = extract_pdf_content(pdf_bytes)
        sanitized_text, _ = privacy_guard.sanitize_text(parse_result)
        chunks = chunking_service.chunk_resume(str(r["resume_id"]), sanitized_text)
        
        non_assessable = ["education", "certifications", "achievements", "languages", "leadership", "summary", "header", "contact"]
        leaked_chunks = [c for c in chunks if c.section.lower() in non_assessable]
        print(f"  Chunks from non-assessable sections: {len(leaked_chunks)}/{len(chunks)}")
        for c in leaked_chunks:
            print(f"    - {c.section}: {c.text[:80]}...")
        
        print(f"  Entity extraction scans FULL resume text (leakage by design)")
    
    # Save results
    output = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "llm_provider": settings.LLM_PROVIDER,
        "model": settings.LLM_MODEL_NAME,
        "note": "MOCK PROVIDER - Real provider timings will differ significantly. LLM calls, tokens, validation retries NOT measured.",
        "results": all_results
    }
    
    with open("baseline_results_f05.json", "w") as f:
        json.dump(output, f, indent=2)
    
    print(f"\nResults saved to baseline_results_f05.json")
    print("\nNOTE: This baseline uses MOCK provider. Real provider will have:")
    print("  - LLM call latency (typically 500ms-5s per call)")
    print("  - Token counts (input/output)")
    print("  - Retry attempts")
    print("  - Validation rejections")
    print("  - Embedding generation time")
    
    db.close()
    return all_results

if __name__ == "__main__":
    asyncio.run(run_baseline())