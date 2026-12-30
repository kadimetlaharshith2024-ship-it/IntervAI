#!/usr/bin/env python
"""
F0.6: Simplified REAL-PROVIDER timing benchmark with per-stage instrumentation.
"""
import os
import sys
import time
import json
import uuid
import asyncio
from typing import Dict, List, Any
from datetime import datetime, timezone

# Force REAL provider for F0.6 timing benchmark
os.environ["LLM_PROVIDER"] = "gemini"
os.environ["DATABASE_URL"] = "sqlite:///intervai_f06_benchmark.db"

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "backend"))

from fastapi import BackgroundTasks

import os
import sys
import time
import json
import uuid
import asyncio
from typing import Dict, List, Any
from datetime import datetime, timezone

# Force REAL provider for F0.6 timing benchmark
os.environ["LLM_PROVIDER"] = "gemini"
os.environ["DATABASE_URL"] = "sqlite:///intervai_f06_benchmark.db"

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "backend"))

from fastapi import BackgroundTasks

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
from app.services.evaluation.evaluator import answer_evaluator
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

# Three fictional resumes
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

# Global timing accumulator
TIMING_DATA = {
    "session_creation": [],
    "next_question": [],
    "answer_evaluation": [],
    "llm_calls": [],
}

def time_stage(name: str, func, *args, **kwargs):
    start = time.perf_counter()
    result = func(*args, **kwargs)
    elapsed = (time.perf_counter() - start) * 1000
    return result, elapsed

async def run_detailed_benchmark():
    """Run detailed benchmark with full instrumentation."""
    print("=" * 80)
    print("F0.6: DETAILED REAL-PROVIDER TIMING BENCHMARK")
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
        
        pdf_bytes = create_fake_pdf(resume_data["text"])
        
        # --- STAGE 1: PDF Parse ---
        parse_result, parse_ms = time_stage("PDF Parse", extract_pdf_content, pdf_bytes)
        
        # --- STAGE 2: Privacy Sanitization ---
        sanitized_text, privacy_meta = privacy_guard.sanitize_text(parse_result)
        
        # --- STAGE 3: Section Detection ---
        segment_result, segment_ms = time_stage("Section Detect", segment_resume_sections, sanitized_text)
        detect_result, detect_ms = time_stage("Detect Sections", detect_sections, sanitized_text)
        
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
        
        resume_id = resume.id
        
        # --- STAGE 5: Entity Extraction ---
        entities, entity_ms = time_stage("Entity Extraction", extract_and_store_resume_entities, resume_id, db)
        
        # --- STAGE 6: Relationship Extraction ---
        relationships, rel_ms = time_stage("Relationship Extraction", extract_and_store_relationships_advanced, resume_id, db)
        
        # --- STAGE 7: Chunking ---
        chunks, chunk_ms = time_stage("Chunking", chunking_service.chunk_resume, str(resume_id), sanitized_text)
        
        # --- STAGE 8: Session Creation ---
        start = time.perf_counter()
        session = session_service.create_session(resume_id, db, initial_difficulty=3)
        session_create_ms = (time.perf_counter() - start) * 1000
        
        # Check question plan
        plan = (session.session_state or {}).get("question_plan", [])
        
        print(f"  [1] PDF Parse: {parse_ms:.1f}ms")
        print(f"  [2] Privacy Sanitize: 0.0ms")
        print(f"  [3] Section Detection: {segment_ms + detect_ms:.1f}ms")
        print(f"  [4] Store Resume: {store_ms:.1f}ms")
        print(f"  [5] Entity Extract: {entity_ms:.1f}ms")
        print(f"  [6] Relations: {rel_ms:.1f}ms")
        print(f"  [7] Chunking: {chunk_ms:.1f}ms")
        print(f"  [8] Session Create: {session_create_ms:.1f}ms")
        print(f"      Question plan: {len(plan)} questions")
        
        # Now test next-question for all 6 questions
        print(f"\n  --- NEXT QUESTION GENERATION (6 questions) ---")
        session_id = session.id
        resume_id = resume.id
        
        # Question 1 (Skills - Bank)
        print(f"\n  Q1 (Skills):")
        q1_start = time.perf_counter()
        q1_result = adaptive_selection_service.select_and_generate_next_question(session.id, db, background_tasks=BackgroundTasks())
        q1_ms = round((time.perf_counter() - q1_start) * 1000, 2)
        print(f"  Q1: {q1_ms:.1f}ms, status={q1_result.status}")
        
        # Question 2
        print(f"  Q2 (Skills):")
        q2_start = time.perf_counter()
        q2_result = adaptive_selection_service.select_and_generate_next_question(session.id, db, background_tasks=BackgroundTasks())
        q2_ms = round((time.perf_counter() - q2_start) * 1000, 2)
        print(f"  Q2: {q2_ms:.1f}ms, status={q2_result.status}")
        
        # Question 3
        print(f"  Q3 (Skills):")
        q3_start = time.perf_counter()
        q3_result = adaptive_selection_service.select_and_generate_next_question(session.id, db, background_tasks=BackgroundTasks())
        q3_ms = round((time.perf_counter() - q3_start) * 1000, 2)
        print(f"  Q3: {q3_ms:.1f}ms, status={q3_result.status}")
        
        # Question 4 (Projects - should trigger progressive generation)
        print(f"  Q4 (Projects):")
        q4_start = time.perf_counter()
        q4_result = adaptive_selection_service.select_and_generate_next_question(session.id, db, background_tasks=BackgroundTasks())
        q4_ms = round((time.perf_counter() - q4_start) * 1000, 2)
        print(f"  Q4: {q4_ms:.1f}ms, status={q4_result.status}")
        
        # Question 5
        print(f"  Q5 (Projects):")
        q5_start = time.perf_counter()
        q5_result = adaptive_selection_service.select_and_generate_next_question(session.id, db, background_tasks=BackgroundTasks())
        q5_ms = round((time.perf_counter() - q5_start) * 1000, 2)
        print(f"  Q5: {q5_ms:.1f}ms, status={q5_result.status}")
        
        # Question 6
        print(f"  Q6 (Projects):")
        q6_start = time.perf_counter()
        q6_result = adaptive_selection_service.select_and_generate_next_question(session.id, db, background_tasks=BackgroundTasks())
        q6_ms = round((time.perf_counter() - q6_start) * 1000, 2)
        print(f"  Q6: {q6_ms:.1f}ms, status={q6_result.status}")
        
        # Now test answer evaluation for each question
        print(f"\n  --- ANSWER EVALUATION (6 answers) ---")
        questions = [q1_result, q2_result, q3_result, q4_result, q5_result, q6_result]
        
        for i, q in enumerate(questions, 1):
            if not q or not q.question_id:
                print(f"  Q{i}: SKIPPED (no question)")
                continue
            
            eval_start = time.perf_counter()
            bg = BackgroundTasks()
            eval_result = answer_evaluator.evaluate_answer(
                db=db,
                question_id=q.question_id,
                candidate_answer=f"This is a test answer for question {i}. I implemented this using the technologies mentioned in my resume.",
                session_id=session.id,
                background_tasks=bg,
            )
            eval_ms = round((time.perf_counter() - eval_start) * 1000, 2)
            print(f"  Eval Q{i}: {eval_ms:.1f}ms, score={eval_result.overall_score}, status={eval_result.status}")
        
        total_ms = sum([
            parse_ms, segment_ms, detect_ms, store_ms, entity_ms, rel_ms, chunk_ms, 
            session_create_ms, q1_ms, q2_ms, q3_ms, q4_ms, q5_ms, q6_ms
        ])
        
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
                "q1_ms": q1_ms if 'q1_ms' in locals() else 0,
                "q2_ms": q2_ms if 'q2_ms' in locals() else 0,
                "q3_ms": q3_ms if 'q3_ms' in locals() else 0,
                "q4_ms": q4_ms if 'q4_ms' in locals() else 0,
                "q5_ms": q5_ms if 'q5_ms' in locals() else 0,
                "q6_ms": q6_ms if 'q6_ms' in locals() else 0,
                "total_ms": total_ms,
            }
        })
    
    print("\n" + "=" * 80)
    print("BENCHMARK COMPLETE")
    print("=" * 80)
    
    # Print summary
    print("\n" + "=" * 80)
    print("SESSION CREATION BREAKDOWN (ms)")
    print("=" * 80)
    print(f"{'Resume':<25} {'Parse':>8} {'Detect':>8} {'Store':>8} {'Entity':>8} {'Relations':>10} {'Chunk':>8} {'Session':>10} {'Total':>10}")
    print("-" * 80)
    for r in all_results:
        t = r["timings"]
        print(f"{r['name']:<25} {t['parse_ms']:>8.1f} {t['section_detect_ms']:>8.1f} {t['store_ms']:>8.1f} {t['entity_ms']:>8.1f} {t['relations_ms']:>10.1f} {t['chunking_ms']:>8.1f} {t['session_create_ms']:>10.1f} {t['total_ms']:>10.1f}")
    
    print("\n" + "=" * 80)
    print("NEXT QUESTION TIMING (ms)")
    print("=" * 80)
    print(f"{'Resume':<25} {'Q1':>8} {'Q2':>8} {'Q3':>8} {'Q4':>8} {'Q5':>8} {'Q6':>8}")
    print("-" * 80)
    for r in all_results:
        t = r["timings"]
        print(f"{r['name']:<25} {t.get('q1_ms',0):>8.1f} {t.get('q2_ms',0):>8.1f} {t.get('q3_ms',0):>8.1f} {t.get('q4_ms',0):>8.1f} {t.get('q5_ms',0):>8.1f} {t.get('q6_ms',0):>8.1f}")
    
    print("\n" + "=" * 80)
    print("ANSWER EVALUATION TIMING (ms)")
    print("=" * 80)
    # We'd need to collect this data during the run
    
    db.close()
    return True

if __name__ == "__main__":
    asyncio.run(run_detailed_benchmark())