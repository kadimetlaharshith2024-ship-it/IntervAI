import re
import logging
import yaml
from pathlib import Path
from typing import List, Dict, List, Optional, Set, Tuple
from collections import defaultdict
from sqlalchemy.orm import Session

from app.core.canonicalizer import (
    CANONICAL_TAXONOMY,
    ALIAS_INDEX,
    canonicalize_entity,
    strip_formatting_artifacts,
    extract_non_overlapping_entities
)
from app.services.resume_service import segment_resume_sections
from app.services.privacy_guard import privacy_guard, ALL_REDACTION_MARKERS
from app.core.config import settings
from app.core.canonicalizer import CANONICAL_TAXONOMY, ALIAS_INDEX

logger = logging.getLogger(__name__)

# Section types that are assessable for technical interviews
ASSESSABLE_SECTIONS = {
    "skills", "technical skills", "technical expertise", "technologies",
    "projects", "technical projects", "personal projects", "academic projects",
    "key projects", "featured projects"
}

# Section types that are NOT assessable for technical interviews
NON_ASSESSABLE_SECTIONS = {
    "education", "certifications", "achievements", "honors", "awards",
    "hackathons", "competitions", "extracurricular", "extracurricular activities",
    "leadership", "positions of responsibility", "languages", "languages & proficiency",
    "summary", "professional summary", "profile", "objective", "career objective",
    "publications", "research", "patents", "papers",
    "education", "academic background", "courses", "coursework"
}

# Section patterns for detection (from resume_service)
SECTION_PATTERNS = {
    "education": [r"(?i)^(?:education|academic background|courses|coursework)\b"],
    "experience": [r"(?i)^(?:work experience|professional experience|experience|employment history|internships|work history)\b"],
    "projects": [r"(?i)^(?:projects|academic projects|personal projects|key projects|technical projects|featured projects)\b"],
    "skills": [r"(?i)^(?:technical skills|skills & tools|core competencies|technologies|skills & abilities|skills)\b"],
    "certifications": [r"(?i)^(?:certifications|licenses & certifications|courses|professional certifications)\b"],
    "achievements": [r"(?i)^(?:achievements|honors & awards|awards|hackathons|competitions|extracurricular activities)\b"],
    "summary": [r"(?i)^(?:professional summary|summary|profile|about me|objective|career objective)\b"],
    "publications": [r"(?i)^(?:publications|research|patents|papers)\b"],
    "languages": [r"(?i)^(?:languages|language proficiency)\b"],
    "leadership": [r"(?i)^(?:leadership|positions of responsibility)\b"],
}

# Combined section patterns for combined headings
COMBINED_SECTION_PATTERNS = {
    "experience_projects": [r"(?i)^(?:experience & projects|work & projects)\b"],
    "skills_tools": [r"(?i)^(?:skills & tools|technologies & tools|tech stack)\b"],
    "education_certifications": [r"(?i)^(?:education & certifications|education & courses)\b"],
    "achievements_extracurricular": [r"(?i)^(?:achievements & extracurricular|honors & activities)\b"],
    "languages_frameworks": [r"(?i)^(?:languages & frameworks|languages & libraries)\b"],
    "leadership_achievements": [r"(?i)^(?:leadership & achievements|leadership & extracurricular)\b"],
    "education_achievements": [r"(?i)^(?:education & achievements|education & honors)\b"],
    "certifications_achievements": [r"(?i)^(?:certifications & achievements|certs & awards)\b"],
    "technical_skills_experience": [r"(?i)^(?:technical skills & experience|skills & experience)\b"],
    "projects_achievements": [r"(?i)^(?:projects & achievements|projects & awards)\b"],
    "education_certifications_courses": [r"(?i)^(?:education, certifications & courses|education & training)\b"],
    "summary_objective": [r"(?i)^(?:summary & objective|profile & objective)\b"],
    "publications_patents": [r"(?i)^(?:publications & patents|research & publications)\b"],
    "languages_tools": [r"(?i)^(?:languages & tools|languages & technologies)\b"],
    "leadership_extracurricular": [r"(?i)^(?:leadership & extracurricular|leadership & activities)\b"],
    "skills_experience_projects": [r"(?i)^(?:skills, experience & projects|skills, experience & projects)\b"],
}

class SkillDiscoveryService:
    """
    Service for discovering and extracting technical skills from resume sections.
    
    This service handles:
    1. Section detection and classification
    2. Skill extraction from assessable sections only
    3. Skill normalization using canonical taxonomy
    4. Skill evidence tracking
    """
    
    def __init__(self):
        self._skill_aliases = self._load_skill_aliases()
        self._skill_section_cache = {}
        
    @property
    def _alias_index(self) -> Dict[str, str]:
        """Backward compatibility alias for _skill_aliases."""
        return self._skill_aliases
    
    def _load_skill_aliases(self) -> Dict[str, str]:
        """Load skill aliases from YAML data file.
        
        Raises:
            FileNotFoundError: If the skill aliases file is not found.
            yaml.YAMLError: If the YAML file is malformed.
            ValueError: If the YAML structure is invalid (missing 'skill_aliases' key).
        """
        SKILL_ALIASES_PATH = Path(__file__).parent.parent / "resources" / "skill_aliases.yaml"
        
        try:
            with open(SKILL_ALIASES_PATH, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f)
        except yaml.YAMLError as e:
            raise yaml.YAMLError(f"Failed to parse skill aliases YAML at {SKILL_ALIASES_PATH}: {e}")
        
        if not isinstance(data, dict):
            raise ValueError(f"Skill aliases YAML must be a dictionary, got {type(data).__name__}")
        
        skill_aliases = data.get('skill_aliases')
        if skill_aliases is None:
            raise ValueError(f"Skill aliases YAML missing required 'skill_aliases' key at {SKILL_ALIASES_PATH}")
        
        if not isinstance(skill_aliases, dict):
            raise ValueError(f"'skill_aliases' must be a dictionary, got {type(skill_aliases).__name__}")
        
        aliases = {}
        for canonical, aliases_list in skill_aliases.items():
            if not isinstance(aliases_list, list):
                raise ValueError(f"Aliases for '{canonical}' must be a list, got {type(aliases_list).__name__}")
            for alias in aliases_list:
                if not isinstance(alias, str):
                    raise ValueError(f"Alias must be a string, got {type(alias).__name__} in '{canonical}'")
                aliases[alias.lower()] = canonical
        return aliases
     
    def normalize_skill(self, skill: str) -> str:
        """Normalize a skill name to its canonical form (lowercase)."""
        return self._skill_aliases.get(skill.lower(), skill.lower())
 
    def discover_skills_from_resume(self, resume_text: str) -> Dict[str, Dict]:
        """
        Discover and extract technical skills from all assessable sections of a resume.
        
        Returns a dictionary mapping canonical skill names to their evidence:
        {
            "Python": {
                "canonical_name": "Python",
                "category": "Language",
                "evidence_sections": ["skills", "projects"],
                "evidence_texts": ["Python", "Python, FastAPI, React"],
                "confidence": 0.95,
                "contexts": ["skills: Python, FastAPI", "projects: Python, FastAPI, React"]
            }
        }
        """
        # Sanitize text first
        clean_text, _ = privacy_guard.sanitize_text(resume_text)
        segmented = segment_resume_sections(clean_text)
        
        # Collect skills from assessable sections only
        skill_evidence = defaultdict(lambda: {
            "canonical_name": "",
            "category": "",
            "evidence_sections": [],
            "evidence_texts": [],
            "confidence": 0.0,
            "contexts": []
        })
        
        # Process assessable sections only
        for section_name, section_text in segmented.items():
            if section_name.lower() not in ASSESSABLE_SECTIONS:
                continue
                
            # Extract skills from this section
            section_skills = self._extract_skills_from_section(section_text, section_name)
            
            for skill_name, skill_info in section_skills.items():
                canonical_name = self.normalize_skill(skill_name)
                if canonical_name.lower() in ["unknown", "general", "redacted"]:
                    continue
                    
                evidence = skill_evidence[canonical_name]
                evidence["canonical_name"] = canonical_name
                evidence["category"] = self._get_skill_category(canonical_name)
                
                if section_name not in evidence["evidence_sections"]:
                    evidence["evidence_sections"].append(section_name)
                evidence["evidence_texts"].extend(skill_info.get("contexts", []))
                evidence["contexts"].extend(skill_info.get("contexts", []))
                evidence["confidence"] = max(evidence["confidence"], skill_info.get("confidence", 0.8))
        
        # Filter out low-confidence skills
        filtered_skills = {
            k: v for k, v in skill_evidence.items() 
            if v["confidence"] >= 0.5
        }
        
        return dict(filtered_skills)
    
    def _extract_skills_from_section(self, section_text: str, section_name: str) -> Dict[str, Dict]:
        """Extract skills from a single section text."""
        skills = {}
        
        if not section_text:
            return skills
            
        lines = [line.strip() for line in section_text.split("\n") if line.strip()]
        
        for line in lines:
            if not line:
                continue
                
            # Check for labeled category line (e.g. "Languages: Java, Python, C, C++, SQL")
            cat_match = re.match(r"^([^:]+):\s*(.*)$", line)
            if cat_match:
                declared_cat = cat_match.group(1).strip()
                items_str = cat_match.group(2).strip()
                items = [i.strip() for i in re.split(r"[,;•|]+", items_str) if i.strip()]
                for raw_item in items:
                    raw_clean = strip_formatting_artifacts(raw_item).strip()
                    if not raw_clean or len(raw_clean) < 1 or len(raw_clean) > 40:
                        continue
                    if any(rm.lower() in raw_clean.lower() for rm in ALL_REDACTION_MARKERS) or "redact" in raw_clean.lower():
                        continue

                    canon, tax_cat = canonicalize_entity(raw_clean)
                    if canon and canon.lower() not in ["unknown", "general", "redacted"]:
                        self._add_skill(skills, canon, declared_cat, line, 0.98)
                    else:
                        self._add_skill(skills, raw_clean, declared_cat, line, 0.85)
            else:
                # Comma/bullet separated line without category prefix
                items = [i.strip() for i in re.split(r"[,;•|]+", line) if i.strip()]
                for raw_item in items:
                    raw_clean = strip_formatting_artifacts(raw_item).strip()
                    if not raw_clean or len(raw_clean) < 1 or len(raw_clean) > 40:
                        continue
                    canon, tax_cat = canonicalize_entity(raw_clean)
                    if canon and canon.lower() not in ["unknown", "general", "redacted"]:
                        self._add_skill(skills, canon, tax_cat, line, 0.96)
        
        return skills
    
    def _add_skill(self, skills: Dict, name: str, category: str, context: str, confidence: float):
        """Add a skill to the skills dictionary."""
        canonical = self.normalize_skill(name)
        if canonical.lower() in ["unknown", "general", "redacted"]:
            return
            
        if canonical not in skills:
            skills[canonical] = {
                "canonical_name": canonical,
                "category": category,
                "contexts": [context],
                "confidence": confidence
            }
        else:
            skills[canonical]["contexts"].append(context)
            skills[canonical]["confidence"] = max(skills[canonical]["confidence"], confidence)
     
    def normalize_skill(self, skill: str) -> str:
        """Normalize a skill name to its canonical form (lowercase)."""
        return self._skill_aliases.get(skill.lower(), skill.lower())
 
    def _get_skill_category(self, skill_name: str) -> str:
        """Get the category for a skill from the taxonomy."""
        tax_entry = CANONICAL_TAXONOMY.get(skill_name)
        if tax_entry:
            return tax_entry.get("category", "General")
        return "General"

    def extract_skill_evidence(self, resume_text: str) -> Dict[str, Dict]:
        """
        Extract skills with their evidence from the resume.
        Returns a dict mapping canonical skill names to their evidence.
        """
        return self.discover_skills_from_resume(resume_text)

    def get_skill_coverage_report(self, resume_text: str) -> Dict:
        """
        Generate a skill coverage report for a resume.
        Returns coverage info for the question bank.
        """
        skills = self.discover_skills_from_resume(resume_text)
        
        # Get question bank coverage for each skill
        from app.services.question_bank_service import get_question_bank_service
        from app.core.database import SessionLocal
        
        db = SessionLocal()
        try:
            coverage = {}
            for skill_name, skill_info in skills.items():
                skill = self.normalize_skill(skill_info["canonical_name"])
                # Query question bank for this skill
                from app.models.question_bank import QuestionBankQuestion
                from app.core.database import SessionLocal
                
                db = SessionLocal()
                try:
                    questions = db.query(QuestionBankQuestion).filter(
                        QuestionBankQuestion.skill == skill,
                        QuestionBankQuestion.is_active == True
                    ).all()
                    
                    by_difficulty = defaultdict(int)
                    topics = set()
                    for q in questions:
                        by_difficulty[q.difficulty_level] += 1
                        topics.add(q.topic)
                    
                    coverage[skill] = {
                        "canonical_name": skill,
                        "category": skill_info["category"],
                        "evidence_sections": skill_info["evidence_sections"],
                        "evidence_texts": skill_info["evidence_texts"],
                        "question_coverage": {
                            "by_difficulty": dict(by_difficulty),
                            "topics_covered": list(topics),
                            "total_questions": len(questions)
                        }
                    }
                finally:
                    db.close()
            
            return coverage
        finally:
            db.close()


# Global instance
skill_discovery_service = SkillDiscoveryService()
