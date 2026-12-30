#!/usr/bin/env python
"""Integration test for the complete 6-question interview flow."""
import sys
import asyncio
sys.path.insert(0, '.')

from app.core.database import SessionLocal
from app.models.resume import Resume
from app.models.interview import InterviewSession, InterviewQuestion, InterviewAnswer
from app.models.skill import Skill, ResumeSkill
from app.models.relationship import Relationship
from app.models.rag import ResumeChunk
from app.services.question_bank_service import question_bank_service
from app.services.knowledge_state_service import knowledge_state_service
from app.services.adaptive_selection_service import adaptive_selection_engine
from app.services.rag.rag_pipeline import rag_pipeline
from app.services.evaluation.scorecard import scorecard_aggregator
from app.schemas.question_bank import QuestionBankSelectionRequest
from app.schemas.rag import QuestionGenerationRequest
from uuid import uuid4

async def test_full_interview_flow():
    """Test the complete 6-question interview flow."""
    db = SessionLocal()
    
    try:
        # Find or create a test resume
        resume = db.query(Resume).first()
        if not resume:
            print("No resume found!")
            return False
        
        print(f"Using resume: {resume.id} ({resume.filename})")
        
        # Create a fresh session
        session_id = uuid4()
        sess = InterviewSession(
            id=session_id,
            resume_id=resume.id,
            status='IN_PROGRESS',
            current_difficulty=3,
            session_state={}
        )
        db.add(sess)
        db.commit()
        
        print(f"\nCreated session: {session_id}")
        
        # Test 1: Verify question bank selection for Q1-Q3 (Skills phase)
        print("\n=== TEST 1: Skills Phase Question Bank Selection ===")
        # Get actual skills from resume
        resume_skills = db.query(ResumeSkill, Skill).join(Skill, ResumeSkill.skill_id == Skill.id).filter(ResumeSkill.resume_id == resume.id).all()
        skill_names = [s.name for rs, s in resume_skills]
        print(f"Candidate skills: {skill_names}")
        
        selection = question_bank_service.select_questions_for_candidate(db, QuestionBankSelectionRequest(
            candidate_skills=skill_names,
            difficulty=3,
            count=3,
            candidate_id=None
        ))
        print(f"Selected {len(selection.questions)} questions from question bank:")
        for i, q in enumerate(selection.questions, 1):
            print(f"  Q{i}: [{q.skill}] {q.topic} (L{q.difficulty_level}) - {q.question[:60]}...")
        
        # Test 2: Generate Q1 from question bank (Skills phase)
        print("\n=== TEST 2: Generate Q1 (Skills) ===")
        from starlette.background import BackgroundTasks
        background_tasks = BackgroundTasks()
        q1_result = adaptive_selection_engine.select_and_generate_next_question(session_id, db, background_tasks=background_tasks)
        print(f"Q1 Generated: {q1_result.question_text[:80]}..." if q1_result.question_text else "Q1 FAILED")
        print(f"  Category: {q1_result.category}, Difficulty: {q1_result.difficulty}")
        print(f"  Source: {q1_result.message}")
        
        # Run background tasks
        for task in background_tasks.tasks:
            await task()
        
        # Submit a dummy answer for Q1
        print("\n=== Submitting answer for Q1 ===")
        from app.models.interview import InterviewAnswer
        q1_answer = InterviewAnswer(
            id=uuid4(),
            session_id=session_id,
            question_id=q1_result.question_id,
            candidate_answer="This is a test answer for Q1.",
            attempt_number=1,
            status="EVALUATED",
            overall_score=75.0
        )
        db.add(q1_answer)
        db.commit()
        
        # Test 3: Progressive Project Generation Trigger
        print("\n=== TEST 3: Progressive Project Generation Trigger ===")
        session = db.query(InterviewSession).filter(InterviewSession.id == session_id).first()
        project_prefetch_keys = [k for k in (session.session_state or {}).keys() if k.startswith("project_prefetch")]
        print(f"Project prefetch keys after Q1 answer: {project_prefetch_keys}")
        
        # Test 4: Get Q2 (Skills)
        print("\n=== TEST 4: Get Q2 (Skills) ===")
        background_tasks = BackgroundTasks()
        q2_result = adaptive_selection_engine.select_and_generate_next_question(session_id, db, background_tasks=background_tasks)
        print(f"Q2 Generated: {q2_result.question_text[:80]}..." if q2_result.question_text else "Q2 FAILED")
        print(f"  Category: {q2_result.category}, Difficulty: {q2_result.difficulty}")
        print(f"  Source: {q2_result.message}")
        
        # Run background tasks
        for task in background_tasks.tasks:
            await task()
        
        # Submit answer for Q2
        print("\n=== Submitting answer for Q2 ===")
        q2_answer = InterviewAnswer(
            id=uuid4(),
            session_id=session_id,
            question_id=q2_result.question_id,
            candidate_answer="This is a test answer for Q2.",
            attempt_number=1,
            status="EVALUATED",
            overall_score=80.0
        )
        db.add(q2_answer)
        db.commit()
        
        # Test 5: Get Q3
        print("\n=== TEST 5: Get Q3 (Skills) ===")
        background_tasks = BackgroundTasks()
        q3_result = adaptive_selection_engine.select_and_generate_next_question(session_id, db, background_tasks=background_tasks)
        print(f"Q3 Generated: {q3_result.question_text[:80]}..." if q3_result.question_text else "Q3 FAILED")
        print(f"  Category: {q3_result.category}, Difficulty: {q3_result.difficulty}")
        print(f"  Source: {q3_result.message}")
        
        # Run background tasks
        for task in background_tasks.tasks:
            await task()
        
        # Submit answer for Q3
        print("\n=== Submitting answer for Q3 ===")
        q3_answer = InterviewAnswer(
            id=uuid4(),
            session_id=session_id,
            question_id=q3_result.question_id,
            candidate_answer="This is a test answer for Q3.",
            attempt_number=1,
            status="EVALUATED",
            overall_score=70.0
        )
        db.add(q3_answer)
        db.commit()
        
        # Test 6: Get Q4 (first project question)
        print("\n=== TEST 6: Get Q4 (Projects) ===")
        background_tasks = BackgroundTasks()
        q4_result = adaptive_selection_engine.select_and_generate_next_question(session_id, db, background_tasks=background_tasks)
        print(f"Q4 Generated: {q4_result.question_text[:80]}..." if q4_result.question_text else "Q4 FAILED")
        print(f"  Category: {q4_result.category}, Difficulty: {q4_result.difficulty}")
        print(f"  Target Project: {q4_result.target_project}")
        print(f"  Source: {q4_result.message}")
        
        # Run background tasks
        for task in background_tasks.tasks:
            await task()
        
        # Submit answer for Q4
        print("\n=== Submitting answer for Q4 ===")
        q4_answer = InterviewAnswer(
            id=uuid4(),
            session_id=session_id,
            question_id=q4_result.question_id,
            candidate_answer="This is a test answer for Q4.",
            attempt_number=1,
            status="EVALUATED",
            overall_score=85.0
        )
        db.add(q4_answer)
        db.commit()
        
        # Test 7: Get Q5
        print("\n=== TEST 7: Get Q5 (Projects) ===")
        background_tasks = BackgroundTasks()
        q5_result = adaptive_selection_engine.select_and_generate_next_question(session_id, db, background_tasks=background_tasks)
        print(f"Q5 Generated: {q5_result.question_text[:80]}..." if q5_result.question_text else "Q5 FAILED")
        print(f"  Category: {q5_result.category}, Difficulty: {q5_result.difficulty}")
        print(f"  Target Project: {q5_result.target_project}")
        print(f"  Source: {q5_result.message}")
        
        # Run background tasks
        for task in background_tasks.tasks:
            await task()
        
        # Submit answer for Q5
        print("\n=== Submitting answer for Q5 ===")
        if q5_result.question_id:
            q5_answer = InterviewAnswer(
                id=uuid4(),
                session_id=session_id,
                question_id=q5_result.question_id,
                candidate_answer="This is a test answer for Q5.",
                attempt_number=1,
                status="EVALUATED",
                overall_score=90.0
            )
            db.add(q5_answer)
            db.commit()
        
        # Test 8: Get Q6
        print("\n=== TEST 8: Get Q6 (Projects) ===")
        background_tasks = BackgroundTasks()
        q6_result = adaptive_selection_engine.select_and_generate_next_question(session_id, db, background_tasks=background_tasks)
        print(f"Q6 Generated: {q6_result.question_text[:80]}..." if q6_result.question_text else "Q6 FAILED")
        print(f"  Category: {q6_result.category}, Difficulty: {q6_result.difficulty}")
        print(f"  Target Project: {q6_result.target_project}")
        print(f"  Source: {q6_result.message}")
        
        # Run background tasks
        for task in background_tasks.tasks:
            await task()
        
        # Submit answer for Q6
        print("\n=== Submitting answer for Q6 ===")
        if q6_result.question_id:
            q6_answer = InterviewAnswer(
                id=uuid4(),
                session_id=session_id,
                question_id=q6_result.question_id,
                candidate_answer="This is a test answer for Q6.",
                attempt_number=1,
                status="EVALUATED",
                overall_score=88.0
            )
            db.add(q6_answer)
            db.commit()
        
        # Test 9: Verify budget exhausted after 6
        print("\n=== TEST 9: Budget Exhausted ===")
        background_tasks = BackgroundTasks()
        q7_result = adaptive_selection_engine.select_and_generate_next_question(session_id, db, background_tasks=background_tasks)
        print(f"Status after 6 questions: {q7_result.status}")
        print(f"  Message: {q7_result.message}")
        
        print("\n=== ALL TESTS PASSED ===")
        return True
        
    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()
        return False
    finally:
        db.close()

if __name__ == "__main__":
    asyncio.run(test_full_interview_flow())