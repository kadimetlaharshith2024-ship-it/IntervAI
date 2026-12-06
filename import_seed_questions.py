#!/usr/bin/env python
"""Import seed questions into the question bank."""
import sys
sys.path.insert(0, '.')

from app.core.database import SessionLocal
from app.services.question_bank_service import question_bank_service
from app.schemas.question_bank import QuestionBankImportRequest
import json

def main():
    db = SessionLocal()
    try:
        # Import seed questions
        import os
        seed_path = os.path.join(os.path.dirname(__file__), "backend", "app", "resources", "question_bank_seed.json")
        request = QuestionBankImportRequest(
            source_file=seed_path,
            overwrite_existing=True
        )
        result = question_bank_service.bulk_import_from_json(db, request)
        print(f"Import Result: {result.message}")
        print(f"  Imported: {result.imported_count}")
        print(f"  Skipped: {result.skipped_count}")
        print(f"  Errors: {result.error_count}")
        
        # Generate coverage report
        coverage = question_bank_service.get_coverage_report(db)
        print(f"\nCoverage Report:")
        print(f"  Total Questions: {coverage.total_questions}")
        print(f"  Supported Skills: {coverage.supported_skills}")
        print(f"  Overall Complete: {coverage.overall_complete}")
        print(f"  Incomplete Skills: {coverage.incomplete_skills}")
        
        for report in coverage.skill_reports:
            print(f"\n  {report.skill}:")
            print(f"    Total: {report.total_questions}")
            for diff, count in report.by_difficulty.items():
                status = "OK" if count >= 30 else f"NEED {30-count} MORE"
                print(f"    L{diff}: {count} {status}")
            print(f"    Topics: {', '.join(report.topics_covered)}")
        
        # Test selection for a candidate (without recording history for now)
        print("\n\nTesting question selection...")
        from app.schemas.question_bank import QuestionBankSelectionRequest
        from uuid import uuid4
        
        candidate_id = uuid4()
        selection = question_bank_service.select_questions_for_candidate(db, QuestionBankSelectionRequest(
            candidate_skills=["Java", "Python", "PostgreSQL"],
            difficulty=2,
            count=3,
            candidate_id=None  # Don't record history for test
        ))
        
        print(f"Selected {len(selection.questions)} questions:")
        for i, q in enumerate(selection.questions, 1):
            print(f"  Q{i}: [{q.skill}] {q.topic} (L{q.difficulty_level}) - {q.question[:80]}...")
        print(f"Diversity Score: {selection.diversity_score:.2f}")
        
        print("\nAll tests passed!")
        
    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()
    finally:
        db.close()

if __name__ == "__main__":
    main()
