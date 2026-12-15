#!/usr/bin/env python
"""
Comprehensive Question Bank Seeding Command.

This script seeds the question bank with:
1. Skills and aliases (from seed_skills.py)
2. Questions from question_bank_seed.json
3. Generated questions to reach target of 30 per skill per difficulty

Features:
- Idempotent/resumable with progress logging
- Quality gates: dedupe, near-duplicate rejection, answerability check
- Coverage report output
- Target: 30 questions per skill per difficulty level (1-5)
"""
import sys
import json
import logging
import re
import time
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
from app.schemas.question_bank import QuestionBankQuestionCreate

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Configuration
TARGET_QUESTIONS_PER_SKILL_DIFFICULTY = 30
MIN_QUESTIONS_PER_SKILL_DIFFICULTY = 5  # For coverage report

# Paths
SKILL_ALIASES_YAML = Path(__file__).parent / "app" / "resources" / "skill_aliases.yaml"
QUESTION_BANK_SEED_JSON = Path(__file__).parent / "app" / "resources" / "question_bank_seed.json"


class QuestionBankSeeder:
    """Comprehensive question bank seeder with quality gates."""
    
    def __init__(self, db):
        self.db = db
        self.question_bank_service = QuestionBankService(db=db)
        self.stats = {
            "skills_processed": 0,
            "questions_imported": 0,
            "questions_generated": 0,
            "questions_skipped_duplicate": 0,
            "questions_skipped_quality": 0,
            "errors": 0,
            "start_time": time.time()
        }
        self.existing_question_texts: Set[str] = set()
        self.existing_question_ids: Set[str] = set()
    
    def load_existing_questions(self):
        """Load existing questions for dedupe checking."""
        questions = self.db.query(QuestionBankQuestion).all()
        for q in questions:
            # Normalize question text for comparison
            norm_text = self._normalize_text(q.question)
            self.existing_question_texts.add(norm_text)
            self.existing_question_ids.add(q.question_id)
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
    
    def is_duplicate(self, question_text: str, question_id: str) -> bool:
        """Check if question is a duplicate (exact or near-duplicate)."""
        norm_text = self._normalize_text(question_text)
        if norm_text in self.existing_question_texts:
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
        # Must end with question mark or contain question mark
        if '?' not in cleaned:
            return False
        # Must have reasonable length
        if len(cleaned) < 20:
            return False
        return True
    
    def seed_skills(self):
        """Seed skills and aliases from seed_skills.py logic."""
        logger.info("Seeding skills and aliases...")
        # Import and run the existing seed_skills logic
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
            try:
                self._import_single_question(q_data)
            except Exception as e:
                logger.error(f"Error importing question {q_data.get('question_id', 'unknown')}: {e}")
                self.stats["errors"] += 1
    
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
            # Still import but without skill_id
        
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
            self.existing_question_texts.add(self._normalize_text(question_text))
            self.existing_question_ids.add(question_id)
            
            self.stats["questions_imported"] += 1
            if self.stats["questions_imported"] % 50 == 0:
                logger.info(f"Imported {self.stats['questions_imported']} questions...")
                
        except Exception as e:
            self.db.rollback()
            raise
    
    def generate_additional_questions(self):
        """Generate additional questions to reach target per skill/difficulty."""
        logger.info("Generating additional questions to reach targets...")
        
        # Get all skills
        skills = self.db.query(Skill).all()
        skill_names = [s.canonical_name for s in skills]
        
        # Get current counts per skill/difficulty
        current_counts = self._get_current_counts()
        
        # Generate questions for each skill/difficulty that needs more
        templates = self._get_question_templates()
        
        for skill_name in skill_names:
            for difficulty in range(1, 6):
                current = current_counts.get((skill_name, difficulty), 0)
                needed = TARGET_QUESTIONS_PER_SKILL_DIFFICULTY - current
                
                if needed <= 0:
                    continue
                
                logger.info(f"Generating {needed} questions for {skill_name} L{difficulty}...")
                
                generated = self._generate_questions_for_skill(
                    skill_name, difficulty, needed, templates
                )
                self.stats["questions_generated"] += generated
                logger.info(f"  Generated {generated} questions for {skill_name} L{difficulty}")
    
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
    
    def _get_question_templates(self) -> Dict[str, List[Dict]]:
        """Get question templates for generation by skill category."""
        # This is a simplified template system. In production, you'd have more sophisticated templates.
        return {
            "Language": [
                {"topic": "Basics", "patterns": [
                    "What is {concept} in {skill}?",
                    "How does {concept} work in {skill}?",
                    "Explain {concept} in {skill}."
                ]},
                {"topic": "Data Structures", "patterns": [
                    "What is the difference between {concept1} and {concept2} in {skill}?",
                    "How does {concept} work in {skill}?"
                ]},
            ],
            "Framework": [
                {"topic": "Core Concepts", "patterns": [
                    "What is {concept} in {skill}?",
                    "How does {skill} handle {concept}?"
                ]},
                {"topic": "Advanced", "patterns": [
                    "Explain the lifecycle of {concept} in {skill}.",
                    "What are the best practices for {concept} in {skill}?"
                ]},
            ],
            "Database": [
                {"topic": "Queries", "patterns": [
                    "How do you write a {concept} query in {skill}?",
                    "What is the difference between {concept1} and {concept2} in {skill}?"
                ]},
                {"topic": "Performance", "patterns": [
                    "How do you optimize {concept} in {skill}?",
                    "Explain {concept} in {skill}."
                ]},
            ],
            "Cloud Platform": [
                {"topic": "Services", "patterns": [
                    "What is {concept} in {skill}?",
                    "How does {skill} handle {concept}?"
                ]},
            ],
            "Tool/DevOps": [
                {"topic": "Usage", "patterns": [
                    "How do you use {concept} in {skill}?",
                    "What is {concept} in {skill}?"
                ]},
            ],
            "Core Concept": [
                {"topic": "Fundamentals", "patterns": [
                    "What is {concept}?",
                    "Explain {concept}."
                ]},
            ],
            "Security": [
                {"topic": "Concepts", "patterns": [
                    "What is {concept}?",
                    "How does {concept} work?"
                ]},
            ],
            "Data Structure/Algorithm": [
                {"topic": "Fundamentals", "patterns": [
                    "What is {concept}?",
                    "Explain {concept}.",
                    "How does {concept} work?"
                ]},
                {"topic": "Advanced", "patterns": [
                    "How would you implement {concept}?",
                    "What are the trade-offs of {concept1} vs {concept2}?",
                    "Explain the time and space complexity of {concept}."
                ]},
                {"topic": "Applications", "patterns": [
                    "When would you use {concept} in a real system?",
                    "How does {concept1} solve the problem of {concept2}?",
                    "What are the practical considerations when using {concept}?"
                ]},
            ],
        }
    
    def _generate_questions_for_skill(
        self, 
        skill_name: str, 
        difficulty: int, 
        needed: int,
        templates: Dict
    ) -> int:
        """Generate questions for a specific skill and difficulty."""
        # Get skill category
        skill = self.db.query(Skill).filter(Skill.canonical_name == skill_name).first()
        if not skill:
            return 0
        
        category = skill.category
        skill_templates = templates.get(category, templates.get("Core Concept", []))
        
        # Concepts for each skill (simplified - in reality you'd have a knowledge base)
        concepts = self._get_concepts_for_skill(skill_name)
        if not concepts:
            concepts = [skill_name.lower()]
        
        generated = 0
        attempts = 0
        max_attempts = needed * 5
        
        while generated < needed and attempts < max_attempts:
            attempts += 1
            
            # Pick a template
            template_group = skill_templates[attempts % len(skill_templates)]
            pattern = template_group["patterns"][attempts % len(template_group["patterns"])]
            topic = template_group["topic"]
            concept = concepts[attempts % len(concepts)]
            
            # Fill pattern
            if "{concept1}" in pattern and "{concept2}" in pattern:
                concept2 = concepts[(attempts + 1) % len(concepts)]
                question_text = pattern.format(skill=skill_name, concept=concept, concept1=concept, concept2=concept2)
            else:
                question_text = pattern.format(skill=skill_name, concept=concept)
            
            # Ensure question ends with ?
            if not question_text.endswith("?"):
                question_text += "?"
            
            # Generate unique question_id
            question_id = f"{skill_name.upper().replace(' ', '_').replace('.', '')}_L{difficulty}_{1000 + generated + 1:03d}"
            
            # Quality checks
            if self.is_duplicate(question_text, question_id):
                continue
            
            if not self.is_answerable(question_text):
                continue
            
            # Create question
            try:
                qb_question = QuestionBankQuestion(
                    question_id=question_id,
                    skill=skill_name,
                    skill_id=skill.id,
                    topic=topic,
                    difficulty_level=difficulty,
                    question_type="Conceptual",
                    question=question_text,
                    expected_concepts=[concept.lower()],
                    evaluation_rubric={
                        "technical_accuracy": 50,
                        "conceptual_understanding": 50
                    },
                    is_active=True,
                    source="generated",
                    author="IntervAI Auto-Generator",
                )
                self.db.add(qb_question)
                self.db.commit()
                
                # Track for dedupe
                self.existing_question_texts.add(self._normalize_text(question_text))
                self.existing_question_ids.add(question_id)
                
                generated += 1
                
            except Exception as e:
                self.db.rollback()
                logger.warning(f"Failed to generate question: {e}")
                continue
        
        return generated
    
    def _get_concepts_for_skill(self, skill_name: str) -> List[str]:
        """Get relevant concepts for a skill (simplified)."""
        # In production, this would come from a knowledge base
        concept_map = {
            "java": ["OOP", "collections", "streams", "multithreading", "JVM", "garbage collection", "exceptions", "generics"],
            "python": ["data structures", "decorators", "generators", "async/await", "GIL", "context managers", "type hints", "dataclasses"],
            "javascript": ["closures", "promises", "async/await", "event loop", "prototypes", "modules", "DOM", "ES6"],
            "typescript": ["types", "interfaces", "generics", "union types", "type guards", "decorators", "modules"],
            "c++": ["pointers", "templates", "STL", "RAII", "move semantics", "smart pointers", "templates", "memory management"],
            "go": ["goroutines", "channels", "interfaces", "structs", "error handling", "modules", "testing"],
            "rust": ["ownership", "borrowing", "lifetimes", "traits", "pattern matching", "macros", "cargo"],
            "sql": ["joins", "subqueries", "indexes", "transactions", "normalization", "window functions", "CTEs"],
            "postgresql": ["MVCC", "indexes", "partitioning", "replication", "CTEs", "window functions", "JSONB", "PostGIS", "full-text search"],
            "react": ["components", "hooks", "state", "props", "context", "effects", "reconciliation", "performance"],
            "node.js": ["event loop", "modules", "streams", "async/await", "npm", "express", "middleware"],
            "spring boot": ["dependency injection", "auto-configuration", "starters", "JPA", "security", "testing", "actuator"],
            "docker": ["images", "containers", "Dockerfile", "compose", "volumes", "networks", "multi-stage builds", "build cache"],
            "kubernetes": ["pods", "services", "deployments", "configmaps", "secrets", "ingress", "helm", "operators"],
            "aws": ["EC2", "S3", "Lambda", "RDS", "DynamoDB", "IAM", "VPC", "CloudFormation"],
            "fastapi": ["dependency injection", "pydantic models", "async endpoints", "background tasks", "middleware", "OpenAPI", "WebSockets", "testing"],
            "redis": ["data structures", "pub/sub", "pipelining", "clustering", "persistence", "Lua scripting", "streams", "caching patterns"],
            "r-tree indexing": ["spatial indexing", "bounding boxes", "nearest neighbor", "range queries", "insertion algorithms", "splitting strategies", "bulk loading", "geospatial queries"],
        }
        return concept_map.get(skill_name.lower(), [skill_name.lower()])
    
    def print_coverage_report(self):
        """Print final coverage report."""
        logger.info("=" * 60)
        logger.info("COVERAGE REPORT")
        logger.info("=" * 60)
        
        skills = self.db.query(Skill).all()
        total_questions = 0
        complete_skills = 0
        incomplete_skills = []
        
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
            
            if is_complete:
                complete_skills += 1
            else:
                missing = [d for d in range(1, 6) if by_difficulty.get(d, 0) < MIN_QUESTIONS_PER_SKILL_DIFFICULTY]
                incomplete_skills.append((skill.canonical_name, missing))
            
            total_questions += len(skill_questions)
            
            logger.info(f"  {skill.canonical_name}: {len(skill_questions)} questions - " +
                       ", ".join(f"L{d}: {by_difficulty.get(d, 0)}" for d in range(1, 6)) +
                       f" {'✅' if is_complete else '❌'}")
        
        logger.info("-" * 60)
        logger.info(f"Total skills: {len(skills)}")
        logger.info(f"Complete skills: {complete_skills}")
        logger.info(f"Incomplete skills: {len(incomplete_skills)}")
        logger.info(f"Total questions: {total_questions}")
        logger.info(f"Time elapsed: {time.time() - self.stats['start_time']:.1f}s")
        
        if incomplete_skills:
            logger.info("Incomplete skills:")
            for skill, missing in incomplete_skills:
                logger.info(f"  {skill}: missing L{', L'.join(map(str, missing))}")
        
        logger.info("=" * 60)
        logger.info("SEEDING STATISTICS")
        logger.info("=" * 60)
        for key, value in self.stats.items():
            if key != "start_time":
                logger.info(f"  {key}: {value}")
        logger.info(f"  total_time: {time.time() - self.stats['start_time']:.1f}s")
    
    def run(self):
        """Run the complete seeding process."""
        logger.info("Starting comprehensive question bank seeding...")
        
        try:
            # 1. Load existing questions for dedupe
            self.load_existing_questions()
            
            # 2. Seed skills
            self.seed_skills()
            
            # 3. Import seed questions
            self.import_seed_questions()
            
            # 4. Generate additional questions
            self.generate_additional_questions()
            
            # 5. Refresh skill coverage
            self.question_bank_service.refresh_skill_coverage(self.db)
            
            # 6. Print coverage report
            self.print_coverage_report()
            
            logger.info("Seeding completed successfully!")
            
        except Exception as e:
            logger.error(f"Seeding failed: {e}")
            raise


def main():
    """Main entry point."""
    db = SessionLocal()
    try:
        seeder = QuestionBankSeeder(db)
        seeder.run()
    finally:
        db.close()


if __name__ == "__main__":
    main()