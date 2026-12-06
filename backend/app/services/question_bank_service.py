import json
import logging
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional, Set
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import func, or_

from app.models.question_bank import QuestionBankQuestion, QuestionBankImportLog, CandidateQuestionHistory
from app.models.user import User
from app.schemas.question_bank import (
    QuestionBankQuestionCreate,
    QuestionBankQuestionUpdate,
    QuestionBankQuestionResponse,
    QuestionBankImportRequest,
    QuestionBankImportResponse,
    QuestionBankCoverageReport,
    QuestionBankCoverageSummary,
    QuestionBankSelectionRequest,
    QuestionBankSelectionResult,
    CandidateQuestionHistoryResponse,
)

logger = logging.getLogger(__name__)

MIN_QUESTIONS_PER_SKILL_DIFFICULTY = 30


class QuestionBankService:
    """Manages the centralized Technical Skills Question Bank."""

    def __init__(self):
        self._skill_aliases = self._build_skill_aliases()

    def _build_skill_aliases(self) -> Dict[str, str]:
        """Build mapping from alias to canonical skill name."""
        aliases = {}
        # Add common aliases
        alias_map = {
            "Java": ["Java", "java", "JAVA"],
            "Python": ["Python", "python", "PYTHON"],
            "JavaScript": ["JavaScript", "javascript", "JS", "js", "TypeScript", "typescript", "TS", "ts"],
            "PostgreSQL": ["PostgreSQL", "postgresql", "Postgres", "postgres", "PSQL", "psql"],
            "MySQL": ["MySQL", "mysql", "MYSQL"],
            "MongoDB": ["MongoDB", "mongodb", "Mongo", "mongo"],
            "Redis": ["Redis", "redis", "REDIS"],
            "Docker": ["Docker", "docker", "DOCKER"],
            "Kubernetes": ["Kubernetes", "kubernetes", "K8s", "k8s"],
            "AWS": ["AWS", "aws", "Amazon Web Services"],
            "GCP": ["GCP", "gcp", "Google Cloud Platform"],
            "Azure": ["Azure", "azure", "Microsoft Azure"],
            "React": ["React", "react", "ReactJS", "reactjs"],
            "Spring Boot": ["Spring Boot", "spring boot", "SpringBoot", "springboot"],
            "FastAPI": ["FastAPI", "fastapi", "FASTAPI"],
            "Node.js": ["Node.js", "node.js", "NodeJS", "nodejs", "Node", "node"],
            "Go": ["Go", "go", "Golang", "golang"],
            "C++": ["C++", "C++", "CPP", "cpp"],
            "C": ["C", "c"],
            "SQL": ["SQL", "sql", "Structured Query Language"],
            "Linux": ["Linux", "linux", "LINUX"],
            "Git": ["Git", "git", "GIT"],
            "REST API": ["REST API", "rest api", "REST", "rest", "RESTful"],
            "GraphQL": ["GraphQL", "graphql", "GRAPHQL"],
            "Microservices": ["Microservices", "microservices", "MICROSERVICES"],
            "CI/CD": ["CI/CD", "ci/cd", "CI CD", "Continuous Integration", "Continuous Deployment"],
        }
        for canonical, aliases_list in alias_map.items():
            for alias in aliases_list:
                aliases[alias.lower()] = canonical
        return aliases

    def normalize_skill(self, skill: str) -> str:
        """Normalize a skill name to its canonical form."""
        return self._skill_aliases.get(skill.lower(), skill)

    def create_question(self, db: Session, data: QuestionBankQuestionCreate) -> QuestionBankQuestionResponse:
        """Create a new question bank entry."""
        # Check for duplicate question_id
        existing = db.query(QuestionBankQuestion).filter(
            QuestionBankQuestion.question_id == data.question_id
        ).first()
        if existing:
            raise HTTPException(status_code=409, detail=f"Question ID '{data.question_id}' already exists.")

        question = QuestionBankQuestion(
            question_id=data.question_id,
            skill=data.skill,
            topic=data.topic,
            difficulty_level=data.difficulty_level,
            question_type=data.question_type,
            question=data.question,
            expected_concepts=data.expected_concepts,
            evaluation_rubric=data.evaluation_rubric,
            is_active=data.is_active,
            source=data.source,
            author=data.author,
        )
        db.add(question)
        db.commit()
        db.refresh(question)
        return QuestionBankQuestionResponse.model_validate(question)

    def bulk_import_from_json(self, db: Session, request: QuestionBankImportRequest) -> QuestionBankImportResponse:
        """Import questions from a JSON file."""
        import_log = QuestionBankImportLog(
            source_file=request.source_file,
            status="PENDING",
        )
        db.add(import_log)
        db.commit()

        try:
            with open(request.source_file, 'r', encoding='utf-8') as f:
                data = json.load(f)

            questions_data = data.get("questions", []) if isinstance(data, dict) else data
            import_log.total_questions = len(questions_data)

            imported = 0
            skipped = 0
            errors = []

            for idx, q_data in enumerate(questions_data):
                try:
                    # Normalize skill name
                    canonical_skill = self.normalize_skill(q_data.get("skill", ""))

                    # Check for existing
                    existing = db.query(QuestionBankQuestion).filter(
                        QuestionBankQuestion.question_id == q_data.get("question_id")
                    ).first()

                    if existing:
                        if request.overwrite_existing:
                            # Update existing
                            existing.skill = canonical_skill
                            existing.topic = q_data.get("topic", "")
                            existing.difficulty_level = q_data.get("difficulty_level", 3)
                            existing.question_type = q_data.get("question_type", "Conceptual")
                            existing.question = q_data.get("question", "")
                            existing.expected_concepts = q_data.get("expected_concepts", [])
                            existing.evaluation_rubric = q_data.get("evaluation_rubric")
                            existing.is_active = q_data.get("is_active", True)
                            existing.source = q_data.get("source", "import")
                            existing.author = q_data.get("author")
                            existing.version += 1
                            existing.updated_at = datetime.now(timezone.utc)
                            imported += 1
                        else:
                            skipped += 1
                    else:
                        question = QuestionBankQuestion(
                            question_id=q_data.get("question_id", f"IMPORT_{uuid.uuid4().hex[:8]}"),
                            skill=canonical_skill,
                            topic=q_data.get("topic", ""),
                            difficulty_level=q_data.get("difficulty_level", 3),
                            question_type=q_data.get("question_type", "Conceptual"),
                            question=q_data.get("question", ""),
                            expected_concepts=q_data.get("expected_concepts", []),
                            evaluation_rubric=q_data.get("evaluation_rubric"),
                            is_active=q_data.get("is_active", True),
                            source=q_data.get("source", "import"),
                            author=q_data.get("author"),
                        )
                        db.add(question)
                        imported += 1

                except Exception as e:
                    errors.append({"index": idx, "error": str(e), "data": q_data})
                    import_log.error_count += 1

            import_log.imported_count = imported
            import_log.skipped_count = skipped
            import_log.errors = errors if errors else None
            import_log.status = "COMPLETED"
            import_log.completed_at = datetime.now(timezone.utc)
            db.commit()

            return QuestionBankImportResponse(
                import_log_id=import_log.id,
                total_questions=import_log.total_questions,
                imported_count=imported,
                skipped_count=skipped,
                error_count=import_log.error_count,
                status=import_log.status,
                message=f"Imported {imported}, skipped {skipped}, errors {import_log.error_count}"
            )

        except Exception as e:
            import_log.status = "FAILED"
            import_log.errors = [{"error": str(e)}]
            import_log.completed_at = datetime.now(timezone.utc)
            db.commit()
            raise HTTPException(status_code=500, detail=f"Import failed: {str(e)}")

    def get_coverage_report(self, db: Session) -> QuestionBankCoverageSummary:
        """Generate completeness report for the question bank."""
        # Get all active questions grouped by skill and difficulty
        questions = db.query(QuestionBankQuestion).filter(
            QuestionBankQuestion.is_active == True
        ).all()

        skill_stats: Dict[str, Dict[int, List[QuestionBankQuestion]]] = defaultdict(lambda: defaultdict(list))
        for q in questions:
            skill_stats[q.skill][q.difficulty_level].append(q)

        supported_skills = sorted(skill_stats.keys())
        skill_reports = []
        incomplete_skills = []

        for skill in supported_skills:
            by_difficulty = {}
            topics_covered = set()
            is_complete = True
            missing_difficulties = []

            for diff in range(1, 6):
                questions_at_diff = skill_stats[skill].get(diff, [])
                by_difficulty[diff] = len(questions_at_diff)
                for q in questions_at_diff:
                    topics_covered.add(q.topic)

                if len(questions_at_diff) < MIN_QUESTIONS_PER_SKILL_DIFFICULTY:
                    is_complete = False
                    missing_difficulties.append(diff)

            if not is_complete:
                incomplete_skills.append(skill)

            skill_reports.append(QuestionBankCoverageReport(
                skill=skill,
                total_questions=sum(by_difficulty.values()),
                by_difficulty=by_difficulty,
                topics_covered=sorted(topics_covered),
                is_complete=is_complete,
                missing_difficulties=missing_difficulties,
            ))

        overall_complete = len(incomplete_skills) == 0

        return QuestionBankCoverageSummary(
            supported_skills=supported_skills,
            total_questions=len(questions),
            skill_reports=skill_reports,
            overall_complete=overall_complete,
            incomplete_skills=incomplete_skills,
        )

    def select_questions_for_candidate(
        self,
        db: Session,
        request: QuestionBankSelectionRequest
    ) -> QuestionBankSelectionResult:
        """
        Deterministically select 3 questions for the Skills phase.
        Ensures topic diversity, avoids repetition, filters by candidate skills.
        """
        # Normalize candidate skills
        normalized_skills = [self.normalize_skill(s) for s in request.candidate_skills]

        # Get candidate's history to avoid repetition
        excluded_ids = set()
        if request.candidate_id:
            history = db.query(CandidateQuestionHistory).filter(
                CandidateQuestionHistory.candidate_id == request.candidate_id
            ).all()
            excluded_ids = {h.question_bank_question_id for h in history}

        if request.exclude_question_ids:
            excluded_ids.update(request.exclude_question_ids)

        # Get eligible questions for candidate's skills at the target difficulty
        eligible_questions = db.query(QuestionBankQuestion).filter(
            QuestionBankQuestion.skill.in_(normalized_skills),
            QuestionBankQuestion.difficulty_level == request.difficulty,
            QuestionBankQuestion.is_active == True,
            QuestionBankQuestion.id.notin_(excluded_ids) if excluded_ids else True
        ).all()

        if not eligible_questions:
            raise HTTPException(
                status_code=404,
                detail=f"No eligible questions found for skills {normalized_skills} at difficulty {request.difficulty}"
            )

        # Group by skill for diversity
        by_skill: Dict[str, List[QuestionBankQuestion]] = defaultdict(list)
        for q in eligible_questions:
            by_skill[q.skill].append(q)

        # Select questions ensuring diversity across skills
        selected = []
        selected_skill_topics = []

        # Priority: skills with fewer total questions in bank (to ensure coverage)
        skill_priority = sorted(
            by_skill.keys(),
            key=lambda s: len(by_skill[s])
        )

        for skill in skill_priority:
            if len(selected) >= request.count:
                break
            questions_for_skill = by_skill[skill]
            # Sort by topic diversity (prefer topics not yet selected)
            selected_topics = {q.topic for q in selected}
            questions_for_skill.sort(key=lambda q: (q.topic in selected_topics, q.topic))
            
            for q in questions_for_skill:
                if len(selected) >= request.count:
                    break
                selected.append(q)
                selected_skill_topics.append(f"{skill}:{q.topic}")

        # Calculate diversity score
        unique_topics = len(set(q.topic for q in selected))
        unique_skills = len(set(q.skill for q in selected))
        diversity_score = (unique_topics + unique_skills) / (2 * len(selected)) if selected else 0.0

        # Record in history
        if request.candidate_id:
            for q in selected:
                history = CandidateQuestionHistory(
                    candidate_id=request.candidate_id,
                    question_bank_question_id=q.id,
                    session_id=None,  # Will be updated when session starts
                    was_evaluated=False,
                )
                db.add(history)
            db.commit()

        return QuestionBankSelectionResult(
            questions=[QuestionBankQuestionResponse.model_validate(q) for q in selected],
            selected_skill_topics=selected_skill_topics,
            diversity_score=diversity_score,
        )

    def get_question(self, db: Session, question_id: UUID) -> QuestionBankQuestionResponse:
        """Get a single question by ID."""
        question = db.query(QuestionBankQuestion).filter(
            QuestionBankQuestion.id == question_id
        ).first()
        if not question:
            raise HTTPException(status_code=404, detail="Question not found")
        return QuestionBankQuestionResponse.model_validate(question)

    def list_questions(
        self,
        db: Session,
        skill: Optional[str] = None,
        difficulty: Optional[int] = None,
        is_active: Optional[bool] = None,
        limit: int = 100,
        offset: int = 0
    ) -> List[QuestionBankQuestionResponse]:
        """List questions with filters."""
        query = db.query(QuestionBankQuestion)
        if skill:
            query = query.filter(QuestionBankQuestion.skill == skill)
        if difficulty:
            query = query.filter(QuestionBankQuestion.difficulty_level == difficulty)
        if is_active is not None:
            query = query.filter(QuestionBankQuestion.is_active == is_active)
        questions = query.order_by(QuestionBankQuestion.skill, QuestionBankQuestion.difficulty_level).offset(offset).limit(limit).all()
        return [QuestionBankQuestionResponse.model_validate(q) for q in questions]

    def update_question(self, db: Session, question_id: UUID, data: QuestionBankQuestionUpdate) -> QuestionBankQuestionResponse:
        """Update a question bank entry."""
        question = db.query(QuestionBankQuestion).filter(
            QuestionBankQuestion.id == question_id
        ).first()
        if not question:
            raise HTTPException(status_code=404, detail="Question not found")

        update_data = data.model_dump(exclude_unset=True)
        for field, value in update_data.items():
            setattr(question, field, value)
        question.version += 1
        question.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(question)
        return QuestionBankQuestionResponse.model_validate(question)

    def deactivate_question(self, db: Session, question_id: UUID) -> QuestionBankQuestionResponse:
        """Soft delete a question."""
        return self.update_question(db, question_id, QuestionBankQuestionUpdate(is_active=False))


question_bank_service = QuestionBankService()
