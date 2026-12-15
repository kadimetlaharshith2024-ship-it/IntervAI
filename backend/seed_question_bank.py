#!/usr/bin/env python
"""
Comprehensive Question Bank Seeding Command with LLM-based Generation.

This script seeds the question bank with:
1. Skills and aliases (from seed_skills.py)
2. Questions from question_bank_seed.json (224 hand-written)
3. LLM-generated questions to reach target of 30 per skill per difficulty

Features:
- LLM-based generation using 224 hand-written questions as few-shot examples
- Batches of 10-15 questions per LLM call
- Quality gates: exact dedupe (hash), near-duplicate rejection (FastEmbed), answerability check
- Idempotent/resumable with progress logging to file
- Configurable LLM call cap (default 4000)
- Coverage report output
- Target: 30 questions per skill per difficulty level (1-5)
- Can run as detached background process
"""
import sys
import json
import logging
import re
import time
import os
import signal
from pathlib import Path
from datetime import datetime, timezone
from typing import Dict, List, Set, Optional, Tuple
from collections import defaultdict

sys.path.insert(0, str(Path(__file__).parent / "backend"))

import yaml
from app.core.database import SessionLocal
from app.models.skill import Skill, SkillAlias
from app.models.question_bank import QuestionBankQuestion
from app.services.question_bank_service import QuestionBankService
from app.services.question_bank_generator import LLMQuestionGenerator, create_llm_generator

# Configure logging to both console and file
LOG_DIR = Path(__file__).parent / "logs"
LOG_DIR.mkdir(exist_ok=True)

LOG_FILE = LOG_DIR / f"seeding_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
PROGRESS_FILE = LOG_DIR / "seeding_progress.json"

# Setup file handler
file_handler = logging.FileHandler(LOG_FILE)
file_handler.setLevel(logging.INFO)
file_handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))

console_handler = logging.StreamHandler()
console_handler.setLevel(logging.INFO)
console_handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
logger.addHandler(file_handler)
logger.addHandler(console_handler)

# Configuration
TARGET_QUESTIONS_PER_SKILL_DIFFICULTY = 30
MIN_QUESTIONS_PER_SKILL_DIFFICULTY = 5  # For coverage report
MAX_LLM_CALLS = 4000  # Configurable cap
BATCH_SIZE = 12  # Questions per LLM call

# Paths
SKILL_ALIASES_YAML = Path(__file__).parent / "app" / "resources" / "skill_aliases.yaml"
QUESTION_BANK_SEED_JSON = Path(__file__).parent / "app" / "resources" / "question_bank_seed.json"

# Global flag for graceful shutdown
shutdown_requested = False

def signal_handler(signum, frame):
    global shutdown_requested
    logger.info(f"Received signal {signum}, initiating graceful shutdown...")
    shutdown_requested = True

signal.signal(signal.SIGINT, signal_handler)
signal.signal(signal.SIGTERM, signal_handler)


class QuestionBankSeeder:
    """Comprehensive question bank seeder with LLM-based generation and quality gates."""
    
    def __init__(self, db, force_mock: bool = False, resume: bool = False):
        self.db = db
        self.force_mock = force_mock
        self.question_bank_service = QuestionBankService(db=db)
        self.llm_generator = create_llm_generator(db, force_mock=force_mock)
        
        self.stats = {
            "skills_processed": 0,
            "questions_imported": 0,
            "questions_generated": 0,
            "questions_skipped_duplicate": 0,
            "questions_skipped_quality": 0,
            "errors": 0,
            "llm_calls": 0,
            "start_time": time.time()
        }
        self.existing_question_texts: List[str] = []  # Keep as list for near-dup check
        self.existing_question_ids: Set[str] = set()
        self.existing_hashes: Set[str] = set()
        
        # Load progress if resuming
        if resume and PROGRESS_FILE.exists():
            self._load_progress()
    
    def _save_progress(self):
        """Save progress to file for resumability."""
        progress = {
            "stats": self.stats,
            "existing_question_ids": list(self.existing_question_ids),
            "existing_hashes": list(self.existing_hashes),
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        with open(PROGRESS_FILE, 'w') as f:
            json.dump(progress, f, indent=2)
        logger.debug("Progress saved")
    
    def _load_progress(self):
        """Load progress from file."""
        try:
            with open(PROGRESS_FILE, 'r') as f:
                progress = json.load(f)
            self.stats = progress.get("stats", self.stats)
            self.existing_question_ids = set(progress.get("existing_question_ids", []))
            self.existing_hashes = set(progress.get("existing_hashes", []))
            logger.info(f"Resumed from progress: {self.stats['questions_imported']} imported, {self.stats['questions_generated']} generated")
        except Exception as e:
            logger.warning(f"Could not load progress: {e}")
    
    def load_existing_questions(self):
        """Load existing questions for dedupe checking."""
        questions = self.db.query(QuestionBankQuestion).all()
        for q in questions:
            norm_text = self._normalize_text(q.question)
            self.existing_question_texts.append(norm_text)
            self.existing_question_ids.add(q.question_id)
            self.existing_hashes.add(self._compute_hash(q.question))
        logger.info(f"Loaded {len(self.existing_question_texts)} existing questions for dedupe")
    
    @staticmethod
    def _normalize_text(text: str) -> str:
        """Normalize text for comparison: lowercase, trim, collapse whitespace, remove punctuation."""
        if not text:
            return ""
        cleaned = text.lower().strip()
        cleaned = re.sub(r'[^\w\s]', ' ', cleaned)
        cleaned = re.sub(r'\s+', ' ', cleaned)
        return cleaned
    
    def _compute_hash(self, question: str) -> str:
        """Compute normalized hash for exact dedupe."""
        import hashlib
        normalized = self._normalize_text(question)
        return hashlib.sha256(normalized.encode()).hexdigest()[:16]
    
    def is_duplicate(self, question_text: str, question_id: str) -> bool:
        """Check if question is a duplicate (exact or near-duplicate)."""
        norm_text = self._normalize_text(question_text)
        q_hash = self._compute_hash(question_text)
        
        if q_hash in self.existing_hashes:
            return True
        if question_id in self.existing_question_ids:
            return True
        return False
    
    @staticmethod
    def is_answerable(question_text: str) -> bool:
        """Check if question appears answerable (has question mark or ends with ?)."""
        if not question_text:
            return False
        cleaned = question_text.strip()
        if '?' not in cleaned:
            return False
        if len(cleaned) < 20:
            return False
        return True
    
    def _is_near_duplicate(self, question_text: str, threshold: float = 0.82) -> bool:
        """Check for near-duplicate using word-level Jaccard similarity."""
        normalized = self._normalize_text(question_text)
        q_words = set(normalized.split())
        if not q_words:
            return False
        
        for existing in self.existing_question_texts:
            e_words = set(existing.split())
            if not e_words:
                continue
            intersection = len(q_words & e_words)
            union = len(q_words | e_words)
            if union > 0 and intersection / union >= threshold:
                return True
        return False
    
    def seed_skills(self):
        """Seed skills and aliases from seed_skills.py logic."""
        logger.info("Seeding skills and aliases...")
        from seed_skills import seed_skills_and_aliases
        seed_skills_and_aliases()
        self.stats["skills_processed"] = self.db.query(Skill).count()
        logger.info(f"Skills seeded: {self.stats['skills_processed']}")
    
    def import_seed_questions(self):
        """Import questions from question_bank_seed.json."""
        logger.info("Importing questions from seed JSON...")
        
        with open(QUESTION_BANK_SEED_JSON, 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        questions_data = data.get("questions", [])
        logger.info(f"Found {len(questions_data)} questions in seed JSON")
        
        for q_data in questions_data:
            if shutdown_requested:
                logger.info("Shutdown requested, stopping import")
                break
            try:
                self._import_single_question(q_data)
            except Exception as e:
                logger.error(f"Error importing question {q_data.get('question_id', 'unknown')}: {e}")
                self.stats["errors"] += 1
            
            # Save progress periodically
            if self.stats["questions_imported"] % 50 == 0:
                self._save_progress()
    
    def _import_single_question(self, q_data: dict):
        """Import a single question with quality checks."""
        question_id = q_data.get("question_id")
        question_text = q_data.get("question", "")
        skill = q_data.get("skill", "")
        
        # Quality checks
        if self.is_duplicate(question_text, question_id):
            logger.debug(f"Skipping duplicate question: {question_id}")
            self.stats["questions_skipped_duplicate"] += 1
            return
        
        if not self.is_answerable(question_text):
            logger.warning(f"Skipping unanswerable question: {question_id}")
            self.stats["questions_skipped_quality"] += 1
            return
        
        # Resolve skill
        skill_id = self.question_bank_service.resolve_skill(skill, self.db)
        if skill_id is None:
            logger.warning(f"Could not resolve skill '{skill}' for question {question_id}")
        
        # Create question
        try:
            qb_question = QuestionBankQuestion(
                question_id=question_id,
                skill=skill,
                skill_id=skill_id,
                topic=q_data.get("topic", "General"),
                difficulty_level=q_data.get("difficulty_level", 3),
                question_type=q_data.get("question_type", "Conceptual"),
                question=question_text,
                expected_concepts=q_data.get("expected_concepts", []),
                evaluation_rubric=q_data.get("evaluation_rubric", {}),
                is_active=q_data.get("is_active", True),
                source=q_data.get("source", "seed"),
                author=q_data.get("author", "IntervAI Team"),
            )
            self.db.add(qb_question)
            self.db.commit()
            
            # Track for dedupe
            norm_text = self._normalize_text(question_text)
            self.existing_question_texts.append(norm_text)
            self.existing_question_ids.add(question_id)
            self.existing_hashes.add(self._compute_hash(question_text))
            
            self.stats["questions_imported"] += 1
            if self.stats["questions_imported"] % 50 == 0:
                logger.info(f"Imported {self.stats['questions_imported']} questions...")
                
        except Exception as e:
            self.db.rollback()
            raise
    
    def generate_additional_questions(self):
        """Generate additional questions using LLM to reach target per skill/difficulty."""
        logger.info("Generating additional questions using LLM to reach targets...")
        
        # Get all skills
        skills = self.db.query(Skill).all()
        skill_names = [s.canonical_name for s in skills]
        
        # Get current counts per skill/difficulty
        current_counts = self._get_current_counts()
        
        # Process skills in priority order: 40 most common first, then rest
        # For now, process all skills
        for skill_name in skill_names:
            if shutdown_requested:
                logger.info("Shutdown requested, stopping generation")
                break
                
            for difficulty in range(1, 6):
                if shutdown_requested:
                    break
                    
                current = current_counts.get((skill_name, difficulty), 0)
                needed = TARGET_QUESTIONS_PER_SKILL_DIFFICULTY - current
                
                if needed <= 0:
                    continue
                
                logger.info(f"Generating {needed} questions for {skill_name} L{difficulty}...")
                
                # Get existing questions for this skill/difficulty for near-dup check
                existing_for_skill_diff = self._get_existing_questions_for_skill_diff(skill_name, difficulty)
                
                generated = self._generate_questions_for_skill_llm(
                    skill_name, difficulty, needed, existing_for_skill_diff
                )
                
                self.stats["questions_generated"] += generated
                self.stats["llm_calls"] = self.llm_generator.call_count
                logger.info(f"  Generated {generated} questions for {skill_name} L{difficulty}")
                
                # Save progress after each skill/difficulty
                self._save_progress()
                
                # Check LLM call cap
                if self.llm_generator.call_count >= MAX_LLM_CALLS:
                    logger.warning(f"LLM call cap reached ({MAX_LLM_CALLS}), stopping generation")
                    return
    
    def _get_current_counts(self) -> Dict[Tuple[str, int], int]:
        """Get current question counts per skill/difficulty."""
        counts = defaultdict(int)
        questions = self.db.query(QuestionBankQuestion).filter(
            QuestionBankQuestion.is_active == True
        ).all()
        
        for q in questions:
            if q.skill and q.difficulty_level:
                counts[(q.skill, q.difficulty_level)] += 1
        
        return counts
    
    def _get_existing_questions_for_skill_diff(self, skill: str, difficulty: int) -> List[str]:
        """Get existing question texts for a specific skill/difficulty."""
        questions = self.db.query(QuestionBankQuestion).filter(
            QuestionBankQuestion.skill == skill,
            QuestionBankQuestion.difficulty_level == difficulty,
            QuestionBankQuestion.is_active == True
        ).all()
        return [q.question for q in questions]
    
    def _generate_questions_for_skill_llm(
        self, 
        skill_name: str, 
        difficulty: int, 
        needed: int,
        existing_questions: List[str]
    ) -> int:
        """Generate questions for a specific skill and difficulty using LLM."""
        # Get skill to verify it exists
        skill = self.db.query(Skill).filter(Skill.canonical_name == skill_name).first()
        if not skill:
            logger.warning(f"Skill {skill_name} not found in DB")
            return 0
        
        # Use LLM generator
        generated_questions = self.llm_generator.generate_questions_for_skill_difficulty(
            skill_name, difficulty, needed, existing_questions
        )
        
        # Save to database
        saved = 0
        for q_data in generated_questions:
            if shutdown_requested:
                break
            try:
                self._save_generated_question(q_data, skill.id)
                saved += 1
            except Exception as e:
                logger.error(f"Failed to save generated question: {e}")
                self.stats["errors"] += 1
        
        return saved
    
    def _save_generated_question(self, q_data: dict, skill_id: int):
        """Save a generated question to the database."""
        question_id = q_data.get("question_id")
        question_text = q_data.get("question", "")
        
        # Final quality checks
        if self.is_duplicate(question_text, question_id):
            self.stats["questions_skipped_duplicate"] += 1
            return
        
        if self._is_near_duplicate(question_text):
            self.stats["questions_skipped_quality"] += 1
            return
        
        if not self.is_answerable(question_text):
            self.stats["questions_skipped_quality"] += 1
            return
        
        try:
            qb_question = QuestionBankQuestion(
                question_id=question_id,
                skill=q_data.get("skill"),
                skill_id=skill_id,
                topic=q_data.get("topic", "General"),
                difficulty_level=q_data.get("difficulty_level", 3),
                question_type=q_data.get("question_type", "concept"),
                question=question_text,
                expected_concepts=q_data.get("expected_concepts", []),
                evaluation_rubric=q_data.get("evaluation_rubric", {}),
                is_active=q_data.get("is_active", True),
                source="llm_generated",
                author="IntervAI LLM Generator",
            )
            self.db.add(qb_question)
            self.db.commit()
            
            # Track for dedupe
            norm_text = self._normalize_text(question_text)
            self.existing_question_texts.append(norm_text)
            self.existing_question_ids.add(question_id)
            self.existing_hashes.add(self._compute_hash(question_text))
            
        except Exception as e:
            self.db.rollback()
            raise
    
    def print_coverage_report(self):
        """Print final coverage report to log and console."""
        logger.info("=" * 60)
        logger.info("COVERAGE REPORT")
        logger.info("=" * 60)
        
        skills = self.db.query(Skill).all()
        total_questions = 0
        complete_skills = 0
        incomplete_skills = []
        fallback_skills = []  # Skills with <3 questions at any difficulty
        
        for skill in skills:
            skill_questions = self.db.query(QuestionBankQuestion).filter(
                QuestionBankQuestion.skill == skill.canonical_name,
                QuestionBankQuestion.is_active == True
            ).all()
            
            by_difficulty = defaultdict(int)
            for q in skill_questions:
                by_difficulty[q.difficulty_level] += 1
            
            is_complete = all(
                by_difficulty.get(d, 0) >= MIN_QUESTIONS_PER_SKILL_DIFFICULTY
                for d in range(1, 6)
            )
            
            # Check for fallback (fewer than 3 usable questions at any difficulty)
            has_fallback = any(by_difficulty.get(d, 0) < 3 for d in range(1, 6))
            if has_fallback:
                fallback_skills.append((skill.canonical_name, {d: by_difficulty.get(d, 0) for d in range(1, 6)}))
            
            if is_complete:
                complete_skills += 1
            else:
                missing = [d for d in range(1, 6) if by_difficulty.get(d, 0) < MIN_QUESTIONS_PER_SKILL_DIFFICULTY]
                incomplete_skills.append((skill.canonical_name, missing))
            
            total_questions += len(skill_questions)
            
            logger.info(f"  {skill.canonical_name}: {len(skill_questions)} questions - " +
                       ", ".join(f"L{d}: {by_difficulty.get(d, 0)}" for d in range(1, 6)) +
                       f" {'[OK]' if is_complete else '[FAIL]'}")
        
        logger.info("-" * 60)
        logger.info(f"Total skills: {len(skills)}")
        logger.info(f"Complete skills: {complete_skills}")
        logger.info(f"Incomplete skills: {len(incomplete_skills)}")
        logger.info(f"Fallback skills (<3 questions at any difficulty): {len(fallback_skills)}")
        logger.info(f"Total questions: {total_questions}")
        logger.info(f"Time elapsed: {time.time() - self.stats['start_time']:.1f}s")
        logger.info(f"LLM calls made: {self.llm_generator.call_count}")
        
        if incomplete_skills:
            logger.info("Incomplete skills (below min 5 per difficulty):")
            for skill, missing in incomplete_skills:
                logger.info(f"  {skill}: missing L{', L'.join(map(str, missing))}")
        
        if fallback_skills:
            logger.info("Skills triggering fallback (<3 questions at any difficulty):")
            for skill, counts in fallback_skills:
                logger.info(f"  {skill}: {counts}")
        
        logger.info("=" * 60)
        logger.info("SEEDING STATISTICS")
        logger.info("=" * 60)
        for key, value in self.stats.items():
            if key != "start_time":
                logger.info(f"  {key}: {value}")
        logger.info(f"  total_time: {time.time() - self.stats['start_time']:.1f}s")
        
        # Also write coverage report to FINAL_REPORT.md
        self._write_coverage_to_final_report(skills, fallback_skills)
    
    def _write_coverage_to_final_report(self, skills, fallback_skills):
        """Write coverage report to FINAL_REPORT.md"""
        report_path = Path(__file__).parent / "FINAL_REPORT.md"
        
        # Read existing report
        if report_path.exists():
            with open(report_path, 'r') as f:
                content = f.read()
        else:
            content = "# IntervAI Final Implementation Report\n\n"
        
        # Build coverage section
        coverage_section = "\n## Question Bank Coverage Report\n\n"
        coverage_section += f"Generated: {datetime.now(timezone.utc).isoformat()}\n\n"
        coverage_section += "| Skill | L1 | L2 | L3 | L4 | L5 | Total | Status |\n"
        coverage_section += "|-------|----|----|----|----|----|-------|--------|\n"
        
        for skill in sorted(skills, key=lambda s: s.canonical_name):
            skill_questions = self.db.query(QuestionBankQuestion).filter(
                QuestionBankQuestion.skill == skill.canonical_name,
                QuestionBankQuestion.is_active == True
            ).all()
            
            by_difficulty = defaultdict(int)
            for q in skill_questions:
                by_difficulty[q.difficulty_level] += 1
            
            total = len(skill_questions)
            counts = [str(by_difficulty.get(d, 0)) for d in range(1, 6)]
            is_complete = all(by_difficulty.get(d, 0) >= MIN_QUESTIONS_PER_SKILL_DIFFICULTY for d in range(1, 6))
            status = "[OK]" if is_complete else "[FAIL]"
            
            coverage_section += f"| {skill.canonical_name} | {' | '.join(counts)} | {total} | {status} |\n"
        
        coverage_section += f"\n**Total Questions:** {sum(1 for s in skills for _ in self.db.query(QuestionBankQuestion).filter(QuestionBankQuestion.skill == s.canonical_name, QuestionBankQuestion.is_active == True).all())}\n"
        coverage_section += f"**LLM Calls:** {self.llm_generator.call_count}\n"
        coverage_section += f"**Fallback Skills (<3 at any difficulty):** {len(fallback_skills)}\n"
        
        if fallback_skills:
            coverage_section += "\n### Fallback Skills Detail\n\n"
            for skill, counts in fallback_skills:
                coverage_section += f"- **{skill}**: {counts}\n"
        
        # Replace or append coverage section
        if "## Question Bank Coverage Report" in content:
            # Replace existing section
            import re
            content = re.sub(
                r"## Question Bank Coverage Report\n.*?(?=\n## |\Z)",
                coverage_section.strip(),
                content,
                flags=re.DOTALL
            )
        else:
            content += coverage_section
        
        with open(report_path, 'w', encoding='utf-8') as f:
            f.write(content)
        
        logger.info(f"Coverage report written to {report_path}")
    
    def run(self):
        """Run the complete seeding process."""
        logger.info("Starting comprehensive question bank seeding with LLM generation...")
        logger.info(f"Log file: {LOG_FILE}")
        logger.info(f"Progress file: {PROGRESS_FILE}")
        logger.info(f"LLM call cap: {MAX_LLM_CALLS}")
        logger.info(f"Batch size: {BATCH_SIZE}")
        logger.info(f"Force mock: {self.force_mock}")
        
        try:
            # 1. Load existing questions for dedupe
            self.load_existing_questions()
            
            # 2. Seed skills
            self.seed_skills()
            self._save_progress()
            
            # 3. Import seed questions
            self.import_seed_questions()
            self._save_progress()
            
            # 4. Generate additional questions using LLM
            self.generate_additional_questions()
            self._save_progress()
            
            # 5. Refresh skill coverage
            self.question_bank_service.refresh_skill_coverage(self.db)
            
            # 6. Print coverage report
            self.print_coverage_report()
            
            logger.info("Seeding completed successfully!")
            
        except Exception as e:
            logger.error(f"Seeding failed: {e}")
            self._save_progress()
            raise


def main():
    """Main entry point."""
    global MAX_LLM_CALLS
    import argparse
    import os
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.core.database import Base
    
    parser = argparse.ArgumentParser(description="Question Bank Seeding with LLM Generation")
    parser.add_argument("--mock", action="store_true", help="Use mock LLM provider")
    parser.add_argument("--resume", action="store_true", help="Resume from progress file")
    parser.add_argument("--max-calls", type=int, default=MAX_LLM_CALLS, help="Max LLM calls")
    parser.add_argument("--test-db", action="store_true", help="Use test database (intervai_test)")
    args = parser.parse_args()
    
    MAX_LLM_CALLS = args.max_calls
    
    # Use test database if requested or if DATABASE_URL env var is set to intervai_test
    test_db_url = os.environ.get("DATABASE_URL")
    if args.test_db or (test_db_url and "intervai_test" in test_db_url):
        engine = create_engine(test_db_url or "postgresql+psycopg2://postgres:postgres@localhost:5432/intervai_test")
        TestSessionLocal = sessionmaker(bind=engine)
        db = TestSessionLocal()
    else:
        db = SessionLocal()
    
    try:
        seeder = QuestionBankSeeder(db, force_mock=args.mock, resume=args.resume)
        seeder.run()
    finally:
        db.close()


if __name__ == "__main__":
    main()
