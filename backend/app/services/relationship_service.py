import re
import uuid
from typing import List, Dict, Optional, Tuple, Set
import spacy
from sqlalchemy.orm import Session
from fastapi import HTTPException

from app.models.resume import Resume
from app.models.relationship import Relationship
from app.models.project import Project
from app.schemas.relationship import RelationshipTriplet
from app.core.canonicalizer import (
    canonicalize_entity,
    is_same_entity,
    strip_formatting_artifacts,
    sanitize_entity_label,
    extract_non_overlapping_entities,
    clean_project_title,
    is_tech_stack_or_tool_list,
    CANONICAL_TAXONOMY,
    ALIAS_INDEX,
    DEPLOYMENT_TARGETS,
)
from app.core.config import settings
from app.services.resume_service import segment_resume_sections
from app.services.privacy_guard import privacy_guard, ALL_REDACTION_MARKERS

try:
    nlp = spacy.load("en_core_web_sm")
except OSError:
    import logging
    logging.getLogger(__name__).warning("spaCy 'en_core_web_sm' model not found. Using blank 'en' pipeline; install during setup to enable full dependency parsing.")
    nlp = spacy.blank("en")

TECH_STACK_PREFIXES = [
    r"(?i)^tech(?:nology)?\s*stack\s*:",
    r"(?i)^technologies\s*(?:used)?\s*:",
    r"(?i)^tools\s*(?:&|and)?\s*technologies\s*:",
    r"(?i)^environment\s*:",
    r"(?i)^core\s*stack\s*:"
]

RELATION_HIERARCHY = {
    "DEVELOPED": 110,
    "SECURED_WITH": 100,
    "CONTAINERIZED_WITH": 95,
    "DEPLOYED_ON": 90,
    "BUILT_WITH": 80,
    "IMPLEMENTED_WITH": 75,
    "INTEGRATES_WITH": 60,
    "USES": 50,
    "HAS_TECHNOLOGY": 40,
    "HAS_SKILL": 30
}

def calculate_calibrated_confidence(
    method: str,
    has_dep_path: bool,
    sentence_len: int,
    evidence_specificity: float
) -> float:
    base = 0.72
    if method == "dependency_parsed":
        base += 0.16
    elif method == "tech_stack_enumeration":
        base += 0.20
    elif method == "section_structural":
        base += 0.22

    if has_dep_path:
        base += 0.05

    if sentence_len > 250:
        base -= 0.05
    elif sentence_len < 120:
        base += 0.03

    score = base * evidence_specificity
    return round(min(max(score, 0.40), 0.99), 2)


LINK_OR_REPO_LINE_RE = re.compile(
    r"^(?:github|gitlab|bitbucket|live\s+demo|demo|view\s+code|repo|repository|deployed|website|link|url)\b|github\s+live\s+demo",
    flags=re.IGNORECASE,
)

TECH_STACK_PREFIX_RE = re.compile(
    r"(?i)^(?:tech(?:nology)?\s*stack|technologies(?:\s+used)?|tools(?:\s*(?:&|and)\s*technologies)?|"
    r"environment|core\s*stack|frameworks|libraries|platforms|stack)\s*[:=]"
)

SECTION_HEADING_KEYWORDS = {
    "projects", "experience", "education", "skills", "achievements",
    "certifications", "publications", "languages", "leadership",
    "summary", "objective", "profile", "about", "references",
    "awards", "honors", "hackathons", "competitions", "courses",
    "licenses", "patents", "volunteer", "interests",
}

DASH_SUBTITLE_SPLIT_RE = re.compile(r"\s+(?:[-–—]{1,2})\s+")

CLAIM_VERB_RE = re.compile(
    r"(?i)\b(?:achieved|improved|reduced|increased|optimized|built|designed|"
    r"implemented|created|developed|engineered|secured|integrated|deployed)\b"
)


def is_body_line(raw_line: str) -> bool:
    """Detect body lines by layout: indented lines or any non-alphanumeric leading glyph (including U+FFFD)."""
    if not raw_line or not raw_line.strip():
        return False
    if raw_line.startswith(("  ", "\t")):
        return True
    first_char = raw_line.lstrip()[0]
    return not first_char.isalnum()


def strip_leading_marker(line: str) -> str:
    """Remove any leading non-alphanumeric bullet glyph and surrounding whitespace."""
    cleaned = line.strip()
    while cleaned and not cleaned[0].isalnum():
        cleaned = cleaned[1:].lstrip()
    return cleaned


def is_link_or_repo_line(line: str) -> bool:
    return bool(LINK_OR_REPO_LINE_RE.search(line.strip()))


def _dedupe_preserve_order(items: List[str]) -> List[str]:
    seen: Set[str] = set()
    result: List[str] = []
    for item in items:
        key = item.strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(item.strip())
    return result


def _extract_technologies_from_text(text: str, alias_index: Dict[str, str]) -> List[str]:
    entities = extract_non_overlapping_entities(text, alias_index)
    techs = [
        canon_ent
        for canon_ent, _, _ in entities
        if canon_ent and canon_ent.lower() not in {"github", "gitlab", "general", "unknown", "redacted"}
    ]
    return _dedupe_preserve_order(techs)


def is_tech_only_line(line: str, alias_index: Dict[str, str]) -> bool:
    """Return True when a line is a tech-stack header or contains only known technology tokens."""
    stripped = line.strip()
    if not stripped:
        return False
    if TECH_STACK_PREFIX_RE.match(stripped):
        return True

    # A 'Title — Subtitle ...' line is a project header unless its leading segment is a known tech
    if "|" not in stripped and DASH_SUBTITLE_SPLIT_RE.search(stripped):
        leading_seg = DASH_SUBTITLE_SPLIT_RE.split(stripped, maxsplit=1)[0].strip().lower()
        if leading_seg and leading_seg not in alias_index and leading_seg.replace(" ", "") not in alias_index:
            return False

    # Remove parenthetical lists before splitting so "React (Vite, Tailwind CSS), Java" stays intact
    outer_text = re.sub(r"\([^)]*\)", "", stripped).strip()
    parts = [p.strip() for p in re.split(r"[,;|/]+", outer_text) if p.strip()]
    if not parts:
        return False

    matched_parts = 0
    for part in parts:
        key = re.sub(r"\s+", " ", part).strip().lower()
        key_no_space = key.replace(" ", "")
        if key in alias_index or key in DEPLOYMENT_TARGETS or key_no_space in alias_index:
            matched_parts += 1

    # Every token matching the skills table means this line is never a project title
    if matched_parts == len(parts):
        return True

    # Handle bare comma-separated tech lists (no pipe header) when a majority are known skills
    if (
        "|" not in stripped
        and len(parts) >= 2
        and not stripped.endswith((".", "?", "!"))
        and not re.search(r"\b(?:built|developed|implemented|using|with|under|supervision)\b", stripped, re.IGNORECASE)
    ):
        ratio = matched_parts / len(parts)
        if ratio >= 0.65 or (len(parts) >= 4 and ratio >= 0.50):
            return True

    return False


def _parse_project_header(line: str, alias_index: Dict[str, str]) -> Tuple[Optional[str], List[str]]:
    """Parse a project header line into (title, header_technologies).

    Supports:
    - 'Title - Subtitle | tech, tech |' and 'Title | tech, tech'
    - 'Title — Subtitle Tech1, Tech2'
    - 'Title' (no technologies)
    """
    stripped = line.strip()
    if not stripped or is_body_line(line) or is_link_or_repo_line(stripped):
        return None, []
    if is_tech_only_line(stripped, alias_index):
        return None, []

    header_techs: List[str] = []
    if "|" in stripped:
        pipe_parts = [p.strip() for p in stripped.split("|") if p.strip()]
        if not pipe_parts:
            return None, []
        title_segment = pipe_parts[0]
        for tech_part in pipe_parts[1:]:
            header_techs.extend(_extract_technologies_from_text(tech_part, alias_index))
    else:
        title_segment = stripped

    dash_parts = [p.strip() for p in DASH_SUBTITLE_SPLIT_RE.split(title_segment) if p.strip()]
    candidate_title = dash_parts[0] if dash_parts else title_segment

    # Guard against subtitle fragments, section headings, or tech-only prefixes
    if not candidate_title or not candidate_title[0].isupper():
        return None, []
    if candidate_title.endswith((".", ",", ";", ":", "?", "!")):
        return None, []
    if candidate_title.lower() in SECTION_HEADING_KEYWORDS:
        return None, []
    if is_tech_only_line(candidate_title, alias_index):
        return None, []

    title = clean_project_title(candidate_title)
    if not title:
        return None, []

    # Pull inline technologies from dash subtitles / trailing tokens (excluding the title itself)
    if len(dash_parts) > 1:
        remainder = " ".join(dash_parts[1:])
        header_techs.extend(_extract_technologies_from_text(remainder, alias_index))

    return title, _dedupe_preserve_order(header_techs)


def chunk_project_blocks(section_text: str) -> List[Tuple[Optional[str], Optional[str], List[str], List[str]]]:
    """Segment project blocks by layout into (title, header_line, body_lines, header_technologies).

    Supports one-line 'Title | tech, tech |', 'Title — Subtitle tech...', two-line
    title + tech line, and projects without technologies or without bullets.
    """
    alias_index = ALIAS_INDEX
    raw_lines = section_text.split("\n")
    project_blocks: List[Tuple[Optional[str], Optional[str], List[str], List[str]]] = []

    current_title: Optional[str] = None
    current_header_line: Optional[str] = None
    current_body_lines: List[str] = []
    current_header_techs: List[str] = []

    def flush_current() -> None:
        nonlocal current_title, current_header_line, current_body_lines, current_header_techs
        if current_title:
            project_blocks.append((
                current_title,
                current_header_line,
                current_body_lines,
                _dedupe_preserve_order(current_header_techs),
            ))
        current_title = None
        current_header_line = None
        current_body_lines = []
        current_header_techs = []

    i = 0
    while i < len(raw_lines):
        raw_line = raw_lines[i]
        stripped = raw_line.strip()

        if not stripped:
            flush_current()
            i += 1
            continue

        if is_link_or_repo_line(stripped):
            i += 1
            continue

        if is_body_line(raw_line):
            if current_title:
                current_body_lines.append(raw_line.rstrip())
            i += 1
            continue

        if is_tech_only_line(stripped, alias_index):
            if current_title:
                techs = _extract_technologies_from_text(stripped, alias_index)
                current_header_techs.extend(techs)
                if not current_body_lines and current_header_line:
                    current_header_line = f"{current_header_line} | {stripped}"
            i += 1
            continue

        parsed_title, header_techs = _parse_project_header(raw_line, alias_index)
        if parsed_title:
            # A lone capitalized word inside an active bullet block (not followed by a tech line)
            # is usually a wrapped word from the previous bullet, not a new project title.
            next_is_tech = False
            if i + 1 < len(raw_lines):
                next_raw = raw_lines[i + 1]
                next_stripped = next_raw.strip()
                next_is_tech = bool(
                    next_stripped
                    and not is_body_line(next_raw)
                    and is_tech_only_line(next_stripped, alias_index)
                )
            is_single_word_continuation = (
                bool(current_title and current_body_lines)
                and "|" not in stripped
                and not DASH_SUBTITLE_SPLIT_RE.search(stripped)
                and len(stripped.split()) == 1
                and not next_is_tech
            )
            if is_single_word_continuation:
                current_body_lines.append(raw_line.rstrip())
                i += 1
                continue

            flush_current()
            current_title = parsed_title
            current_header_line = stripped
            current_header_techs = list(header_techs)
            current_body_lines = []

            # Consume an immediately following tech-only line as part of this project's header
            if next_is_tech:
                next_stripped = raw_lines[i + 1].strip()
                current_header_techs.extend(_extract_technologies_from_text(next_stripped, alias_index))
                current_header_line = f"{current_header_line} | {next_stripped}"
                i += 1
            i += 1
            continue

        # Non-title, non-bullet continuation line belongs to the active project body
        if current_title:
            current_body_lines.append(raw_line.rstrip())
        i += 1

    flush_current()
    return project_blocks


def extract_and_store_projects(
    resume_id: uuid.UUID,
    db: Session,
    project_blocks: List[Tuple[Optional[str], Optional[str], List[str], List[str]]],
) -> List[Project]:
    """Replace all Project records for a resume from parsed project blocks (no duplicates)."""
    # Replace rather than append so re-analysis never duplicates projects
    db.query(Project).filter(Project.resume_id == resume_id).delete(synchronize_session=False)
    db.flush()

    projects: List[Project] = []
    for idx, block in enumerate(project_blocks, 1):
        context_title, header_line, body_lines, header_technologies = block
        if not context_title:
            continue

        clean_title, _ = privacy_guard.sanitize_text(context_title)
        clean_title = clean_title.strip()
        if not clean_title:
            continue

        body_technologies: List[str] = []
        evidence_texts: List[str] = []
        claims: List[str] = []

        for raw_body_line in body_lines:
            cleaned_line = strip_leading_marker(raw_body_line)
            if not cleaned_line or is_link_or_repo_line(cleaned_line):
                continue
            sanitized_line, _ = privacy_guard.sanitize_text(cleaned_line)
            sanitized_line = sanitized_line.strip()
            if not sanitized_line:
                continue

            evidence_texts.append(sanitized_line)
            body_technologies.extend(_extract_technologies_from_text(sanitized_line, ALIAS_INDEX))
            if CLAIM_VERB_RE.search(sanitized_line):
                claims.append(sanitized_line)

        all_technologies = _dedupe_preserve_order(list(header_technologies) + body_technologies)
        clean_header, _ = privacy_guard.sanitize_text(header_line or clean_title)
        description_parts = [clean_header.strip()] + evidence_texts
        raw_description = "\n".join(p for p in description_parts if p)

        project = Project(
            resume_id=resume_id,
            project_identifier=f"P{idx}",
            name=clean_title,
            raw_description=raw_description,
            structured_summary="\n".join(evidence_texts) if evidence_texts else None,
            technologies=all_technologies,
            claims=claims,
            evidence_texts=evidence_texts,
        )
        db.add(project)
        projects.append(project)

    db.flush()
    return projects


def parse_experience_section(section_text: str, known_skills: Dict[str, str]) -> List[RelationshipTriplet]:
    """
    Extracts employment facts from Experience section without confusing employers with projects.
    - Anchors: Candidate -[WORKED_AT]-> Employer and Candidate -[WORKED_AS]-> Job Title
    - Accomplishments: Candidate -[BUILT_WITH]-> Technology in context of Employer
    """
    lines = [l.strip() for l in section_text.split("\n") if l.strip()]
    triplets: List[RelationshipTriplet] = []

    current_employer: Optional[str] = None
    current_role: Optional[str] = None

    for i, line in enumerate(lines):
        is_bullet = bool(re.match(r"^[\s●•*–]\s*|^\s*-\s+", line))
        is_tech = any(re.search(pref, line) for pref in TECH_STACK_PREFIXES)

        # Check if line is an employment header (e.g. "SpeechLogix Technologies -- Software Engineer Intern | May 2026 - June 2026")
        if not is_bullet and not is_tech and (any(sep in line for sep in ["|", "–", "—", " -- "]) or re.search(r"\s+-\s+", line)):
            parts = [p.strip() for p in re.split(r"\s*\|\s*|\s*[\–\—]\s*|\s+--\s+|\s+-\s+", line) if p.strip()]
            employer_cand = None
            role_cand = None

            for part in parts:
                clean_part = strip_formatting_artifacts(part).strip()
                if not clean_part:
                    continue
                # Date parts
                if re.search(r"(?i)\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|\d{4}|present)\b", clean_part):
                    continue
                # Role parts
                if re.search(r"(?i)\b(?:intern|engineer|developer|lead|architect|manager|consultant|analyst|specialist|officer|associate|programmer)\b", clean_part):
                    role_cand = clean_part
                else:
                    clean_emp = re.sub(r"[\|\–\—\-]+$", "", clean_part).strip()
                    if 2 <= len(clean_emp) <= 60 and len(clean_emp.split()) <= 7:
                        employer_cand = clean_emp

            if employer_cand or role_cand:
                current_employer = employer_cand or "Employer"
                current_role = role_cand

                if employer_cand:
                    triplets.append(RelationshipTriplet(
                        source_entity="Candidate",
                        relation_type="WORKED_AT",
                        target_entity=employer_cand,
                        section="Experience",
                        context_entity=employer_cand,
                        evidence_text=line,
                        confidence=0.98,
                        extraction_method="section_structural"
                    ))

                if role_cand:
                    triplets.append(RelationshipTriplet(
                        source_entity="Candidate",
                        relation_type="WORKED_AS",
                        target_entity=role_cand,
                        section="Experience",
                        context_entity=current_employer,
                        evidence_text=line,
                        confidence=0.96,
                        extraction_method="section_structural"
                    ))
                continue

        # Body bullet lines within this employment entry
        if current_employer:
            if is_tech:
                tech_triplets = parse_tech_stack_line(line, "Candidate", "Experience")
                for t in tech_triplets:
                    t.context_entity = current_employer
                triplets.extend(tech_triplets)
            else:
                ling_triplets = parse_linguistic_sentence(line, context_name=None, section="Experience", known_skills=known_skills)
                for t in ling_triplets:
                    t.context_entity = current_employer
                triplets.extend(ling_triplets)

    return triplets

def parse_tech_stack_line(line: str, context_name: Optional[str], section: str) -> List[RelationshipTriplet]:
    triplets = []
    content = line
    for pref in TECH_STACK_PREFIXES:
        content = re.sub(pref, "", content).strip()

    tokens = re.split(r"[,;/•\|\(\)]+", content)
    root_node = context_name if context_name else "Candidate"
    rel_type = "HAS_TECHNOLOGY" if context_name else "HAS_SKILL"

    seen_in_line = set()
    for raw in tokens:
        raw_clean = strip_formatting_artifacts(raw)
        if not raw_clean or len(raw_clean) > 35:
            continue
        canon, cat = canonicalize_entity(raw_clean)
        if not canon or canon.lower() in seen_in_line or canon.lower() in ["unknown", "redacted"]:
            continue
        if cat in ["Unknown", "Redacted"]:
            continue
        from app.services.knowledge_state_service import JUNK_TOPIC_BLOCKLIST
        if canon.lower() in JUNK_TOPIC_BLOCKLIST or raw_clean.lower() in JUNK_TOPIC_BLOCKLIST:
            continue
        seen_in_line.add(canon.lower())

        triplets.append(RelationshipTriplet(
            source_entity=root_node,
            relation_type=rel_type,
            target_entity=canon,
            section=section,
            context_entity=context_name,
            evidence_text=line.strip()[:400],
            confidence=calculate_calibrated_confidence("tech_stack_enumeration", True, len(line), 0.96),
            extraction_method="tech_stack_enumeration"
        ))

    return triplets

def parse_linguistic_sentence(
    sentence: str,
    context_name: Optional[str],
    section: str,
    known_skills: Dict[str, str]
) -> List[RelationshipTriplet]:
    triplets = []
    sent_text = strip_formatting_artifacts(sentence)
    lower_sent = sent_text.lower()
    root_context = context_name if context_name else "Candidate"

    matched_entities = extract_non_overlapping_entities(sent_text, known_skills)

    # Dynamic entity extraction for unseen technologies in engineering phrases:
    # (e.g. "using DuckDB", "built with Svelte", "integrated with NATS", "backed by ChromaDB")
    claimed_spans = [(m[1], m[2]) for m in matched_entities]
    dynamic_verbal_pattern = re.compile(
        r"(?i)\b(?:built\s+with|developed\s+with|using|implemented\s+with|integrated\s+with|deployed\s+on|powered\s+by|backed\s+by)\s+([A-Za-z0-9+#_.-]+(?:\s+[A-Za-z0-9+#_.-]+)?)"
    )
    DYNAMIC_STOPWORDS = {
        "a", "an", "the", "and", "or", "in", "on", "at", "to", "for", "of", "with",
        "by", "from", "up", "about", "into", "over", "after", "various", "multiple",
        "several", "modern", "scalable", "custom", "distributed", "internal", "external",
        "new", "different", "complex", "simple", "efficient", "robust", "high", "low",
        "large", "small", "real", "time", "real-time", "production", "enterprise",
        "vanilla", "scratch", "standard", "pure", "raw", "clean", "best"
    }
    for dyn_match in dynamic_verbal_pattern.finditer(sent_text):
        cand_raw = dyn_match.group(1).strip()
        cand_low = cand_raw.lower()
        if cand_low not in DYNAMIC_STOPWORDS and len(cand_raw) >= 2 and not cand_raw.isdigit():
            sp_start, sp_end = dyn_match.start(1), dyn_match.end(1)
            if not any(not (sp_end <= c_s or sp_start >= c_e) for c_s, c_e in claimed_spans):
                canon_cand, _ = canonicalize_entity(cand_raw)
                if canon_cand and canon_cand.lower() not in ["unknown"]:
                    matched_entities.append((canon_cand, sp_start, sp_end))
                    claimed_spans.append((sp_start, sp_end))

    matched_entities.sort(key=lambda x: x[1])
    if not matched_entities:
        return []

    # 1. Specialized Semantic Classifiers for Docker, Deployment & Security
    if "docker" in lower_sent and any(w in lower_sent for w in ["container", "dockerized", "containerized"]):
        triplets.append(RelationshipTriplet(
            source_entity=root_context,
            relation_type="CONTAINERIZED_WITH",
            target_entity="Docker",
            section=section,
            context_entity=context_name,
            evidence_text=sent_text[:400],
            confidence=0.96,
            extraction_method="dependency_parsed"
        ))

    for deploy_alias, deploy_canon in DEPLOYMENT_TARGETS.items():
        if re.search(rf"\b(?:deployed|hosted|running)\b.*?\b{deploy_alias}\b", lower_sent) or \
           re.search(rf"\b{deploy_alias}\b.*?\b(?:deployment|hosting)\b", lower_sent):
            triplets.append(RelationshipTriplet(
                source_entity=root_context,
                relation_type="DEPLOYED_ON",
                target_entity=deploy_canon,
                section=section,
                context_entity=context_name,
                evidence_text=sent_text[:400],
                confidence=0.95,
                extraction_method="dependency_parsed"
            ))

    if any(w in lower_sent for w in ["jwt", "spring security", "oauth", "auth", "stateless"]):
        for entity_name, _, _ in matched_entities:
            if entity_name in ["JWT", "Spring Security", "OAuth2"]:
                triplets.append(RelationshipTriplet(
                    source_entity=root_context,
                    relation_type="SECURED_WITH",
                    target_entity=entity_name,
                    section=section,
                    context_entity=context_name,
                    evidence_text=sent_text[:400],
                    confidence=0.95,
                    extraction_method="dependency_parsed"
                ))

    # 2. General Construction / Engineering Accomplishments
    if context_name or any(w in lower_sent for w in [
        "built", "developed", "architected", "engineered", "created", "using", "used",
        "implemented", "utilizing", "replaced", "leveraged", "integrated", "processed",
        "expanded", "optimized", "designed", "powered", "linking", "bridging"
    ]):
        for entity_name, _, _ in matched_entities:
            if entity_name in ["Docker", "Vercel", "Render", "JWT", "Spring Security"]:
                continue
            triplets.append(RelationshipTriplet(
                source_entity=root_context,
                relation_type="BUILT_WITH",
                target_entity=entity_name,
                section=section,
                context_entity=context_name,
                evidence_text=sent_text[:400],
                confidence=0.92,
                extraction_method="dependency_parsed"
            ))

    # 3. Inter-Entity Dependencies (True architectural integration only)
    if len(matched_entities) >= 2:
        NON_SOURCE_ENTITIES = {
            "r-tree indexing", "geojson", "shapely", "numpy", "pandas",
            "pydantic", "pydantic v2", "jwt", "rest apis"
        }
        for i in range(len(matched_entities)):
            for j in range(len(matched_entities)):
                if i == j:
                    continue
                src_entity = matched_entities[i][0]
                tgt_entity = matched_entities[j][0]

                if is_same_entity(src_entity, tgt_entity):
                    continue

                if src_entity.lower() in NON_SOURCE_ENTITIES:
                    continue

                src_pos = matched_entities[i][2]
                tgt_pos = matched_entities[j][1]

                if 0 < (tgt_pos - src_pos) < 60:
                    span_between = lower_sent[src_pos:tgt_pos]
                    rel = None
                    if re.search(r"\b(?:integrated\s+with|integrating\s+with|linking\s+to|bridging\s+with|connected\s+to)\b", span_between):
                        rel = "INTEGRATES_WITH"
                    elif re.search(r"\b(?:backed\s+by|paired\s+with|persisted\s+in|using|uses)\b", span_between):
                        rel = "USES"
                    elif re.search(r"\b(?:built\s+with|developed\s+with)\b", span_between) and not re.search(r"\b(?:in|over|via)\b", span_between):
                        rel = "BUILT_WITH"

                    if rel:
                        triplets.append(RelationshipTriplet(
                            source_entity=src_entity,
                            relation_type=rel,
                            target_entity=tgt_entity,
                            section=section,
                            context_entity=context_name,
                            evidence_text=sent_text[:400],
                            confidence=0.93,
                            extraction_method="dependency_parsed"
                        ))

    return triplets

def parse_education_section(text: str) -> List[RelationshipTriplet]:
    triplets = []
    lines = [strip_formatting_artifacts(l) for l in text.split("\n") if l.strip()]

    degree_pattern = r"(?i)\b(?:Bachelor\s+of\s+[A-Za-z\s]+|B\.?Tech|B\.?E\.?|Master\s+of\s+[A-Za-z\s]+|M\.?Tech|B\.?S\.?|M\.?S\.?)\b"
    major_pattern = r"(?i)(?:in|,)\s+([A-Za-z\s&]+?)(?=\s*\||\s*\d{4}|$)"
    inst_pattern = r"(?i)\b(Vellore Institute of Technology|VIT\s+[A-Za-z]+|VIT|IIT\s+[A-Za-z]+|NIT\s+[A-Za-z]+|University|College|Institute)\b"

    for line in lines:
        cleaned_line = strip_formatting_artifacts(line)
        deg_match = re.search(degree_pattern, cleaned_line)
        inst_match = re.search(inst_pattern, cleaned_line)

        if deg_match:
            degree_str = deg_match.group(0).strip()
            major_match = re.search(major_pattern, cleaned_line)
            major = major_match.group(1).strip() if major_match else degree_str

            if len(major) > 3 and major.lower() not in ["technology", "engineering", "science"]:
                triplets.append(RelationshipTriplet(
                    source_entity="Candidate",
                    relation_type="STUDIED",
                    target_entity=major.title(),
                    section="Education",
                    context_entity=None,
                    evidence_text=line[:400],
                    confidence=0.96,
                    extraction_method="section_structural"
                ))

        if inst_match:
            triplets.append(RelationshipTriplet(
                source_entity="Candidate",
                relation_type="ATTENDED",
                target_entity=inst_match.group(0).strip(),
                section="Education",
                context_entity=None,
                evidence_text=line[:400],
                confidence=0.98,
                extraction_method="section_structural"
            ))

    return triplets

def parse_language_section(text: str) -> List[RelationshipTriplet]:
    triplets = []
    KNOWN_LANGUAGES = {
        "english", "telugu", "hindi", "tamil", "kannada", "malayalam", 
        "spanish", "french", "german", "mandarin", "japanese"
    }
    tokens = re.split(r"[\n,\|;•]+", text)
    for tok in tokens:
        clean = strip_formatting_artifacts(re.sub(r"\(.*?\)", "", tok))
        if clean.lower() in KNOWN_LANGUAGES:
            triplets.append(RelationshipTriplet(
                source_entity="Candidate",
                relation_type="SPEAKS",
                target_entity=clean.title(),
                section="Languages",
                context_entity=None,
                evidence_text=tok.strip()[:200],
                confidence=0.99,
                extraction_method="section_structural"
            ))
    return triplets

def parse_certifications_section(text: str) -> List[RelationshipTriplet]:
    triplets = []
    lines = [strip_formatting_artifacts(l) for l in text.split("\n") if len(l.strip()) > 3]
    for line in lines:
        clean = re.sub(r"(?i)\(view[-_\s]*certificate\)", "", line).strip()
        # A single line might list multiple certifications or courses separated by pipes or semicolons
        sub_items = [s.strip() for s in re.split(r"\s*\|\s*|\s*;\s*", clean) if s.strip()]
        for item in sub_items:
            norm_item = item.lower()
            # 1. In-Progress Certifications
            if re.search(r"(?i)\b(?:in\s+progress|pursuing|studying|scheduled)\b", norm_item):
                clean_name = re.sub(r"(?i)\s*[\(\[]?(?:in\s+progress|pursuing|studying|scheduled)[\)\]]?", "", item).strip()
                clean_name = strip_formatting_artifacts(clean_name).strip(" -—–|")
                if len(clean_name) >= 3:
                    formatted_name = re.sub(r"(?i)\baws\b", "AWS", clean_name[:80].title())
                    formatted_name = re.sub(r"(?i)\bgcp\b", "GCP", formatted_name)
                    triplets.append(RelationshipTriplet(
                        source_entity="Candidate",
                        relation_type="PURSUING_CERTIFICATION",
                        target_entity=formatted_name,
                        section="Certifications",
                        context_entity=None,
                        evidence_text=item[:400],
                        confidence=0.95,
                        extraction_method="section_structural"
                    ))
            # 2. Online Courses (Udemy, Coursera, etc.)
            elif re.search(r"(?i)\b(?:udemy|coursera|edx|pluralsight|course|masterclass|bootcamp)\b", norm_item):
                clean_name = strip_formatting_artifacts(item).strip(" -—–|")
                if len(clean_name) >= 3:
                    triplets.append(RelationshipTriplet(
                        source_entity="Candidate",
                        relation_type="COMPLETED_COURSE",
                        target_entity=clean_name[:80],
                        section="Certifications",
                        context_entity=None,
                        evidence_text=item[:400],
                        confidence=0.95,
                        extraction_method="section_structural"
                    ))
            # 3. Earned Accredited Certifications
            else:
                parts = re.split(r"\s*[—–\-]\s*", item)
                cert_name = strip_formatting_artifacts(parts[0]).strip()
                if len(cert_name) >= 3:
                    triplets.append(RelationshipTriplet(
                        source_entity="Candidate",
                        relation_type="EARNED_CERTIFICATION",
                        target_entity=cert_name[:80].title(),
                        section="Certifications",
                        context_entity=None,
                        evidence_text=item[:400],
                        confidence=0.95,
                        extraction_method="section_structural"
                    ))
    return triplets

def parse_achievements_section(text: str) -> List[RelationshipTriplet]:
    triplets = []
    lines = [strip_formatting_artifacts(l) for l in text.split("\n") if len(l.strip()) > 5]
    for line in lines:
        if any(lang in line.lower() for lang in ["english", "telugu", "hindi", "native", "conversational"]):
            continue

        clean = strip_formatting_artifacts(line)
        norm_line = clean.lower()

        # Hackathon / Competition Event Detection
        event_match = re.search(r"(?i)\b([A-Za-z0-9_-]+(?:\s+[A-Za-z0-9_-]+)?\s+Hackathon)\b", clean)
        event_name = event_match.group(1).title() if event_match else None

        # Hackathon Participation (e.g. 'Hackathon Participant (SDG-focused MVP) - Celestia')
        if not event_name and "hackathon" in norm_line:
            trailing_event = re.search(r"[-–—]\s*([A-Za-z0-9\s]+?)\s*$", clean)
            if trailing_event and len(trailing_event.group(1).strip()) >= 3:
                cand_name = trailing_event.group(1).strip()
                if "hackathon" not in cand_name.lower():
                    event_name = f"{cand_name} Hackathon"
                else:
                    event_name = cand_name
            else:
                event_name = "Hackathon"

        # Award / Winner Recognition (e.g. 'Winner - Best Freshers Award')
        award_match = re.search(
            r"(?i)\b(?:Winner\s*[-–:]\s*|awarded\s+|won\s+|secured\s+)([A-Za-z0-9\s&]+?)(?:;|\.|\b(?:ranking|led|built|among|in\s+\d+)\b|$)",
            clean
        )
        if award_match:
            award_title = award_match.group(1).strip().title()
            triplets.append(RelationshipTriplet(
                source_entity="Candidate",
                relation_type="WON",
                target_entity=award_title[:60],
                section="Achievements",
                context_entity=event_name,
                evidence_text=clean[:400],
                confidence=0.96,
                extraction_method="section_structural"
            ))

        # Event Participation Link
        if event_name:
            triplets.append(RelationshipTriplet(
                source_entity="Candidate",
                relation_type="PARTICIPATED_IN",
                target_entity=event_name,
                section="Achievements",
                context_entity=event_name,
                evidence_text=clean[:400],
                confidence=0.95,
                extraction_method="section_structural"
            ))

        # Rank / Placement Recognition (e.g. '1st among 32 teams' or '1st place')
        rank_match = re.search(r"(?i)\b(\d+(?:st|nd|rd|th)\s+(?:place|among\s+\d+\s+teams))\b", clean)
        if rank_match and not award_match:
            target_entity = rank_match.group(1).title()
            triplets.append(RelationshipTriplet(
                source_entity="Candidate",
                relation_type="ACHIEVED",
                target_entity=target_entity[:60],
                section="Achievements",
                context_entity=event_name,
                evidence_text=clean[:400],
                confidence=0.92,
                extraction_method="section_structural"
            ))
        elif not event_name and not award_match:
            # Fallback for generic achievement lines
            head = re.split(r"[,;\|–—]", clean)[0].strip()
            target_entity = re.sub(r"(?i)^(?:secured|won|awarded|achieved)\s+", "", head).strip().title()
            if len(target_entity) >= 3:
                triplets.append(RelationshipTriplet(
                    source_entity="Candidate",
                    relation_type="ACHIEVED",
                    target_entity=target_entity[:60],
                    section="Achievements",
                    context_entity=None,
                    evidence_text=clean[:400],
                    confidence=0.92,
                    extraction_method="section_structural"
                ))
    return triplets

def validate_evidence(triplet: RelationshipTriplet) -> bool:
    if not triplet.evidence_text or len(triplet.evidence_text.strip()) < 5:
        return False
    if not triplet.target_entity or len(triplet.target_entity.strip()) < 2:
        return False

    t_norm = triplet.target_entity.lower().strip()
    ev_norm = triplet.evidence_text.lower().strip()

    target_tokens = [t for t in re.split(r"[\s\-_]+", t_norm) if len(t) > 2]
    has_target_mention = any(tok in ev_norm for tok in target_tokens) or (t_norm in ev_norm)
    if has_target_mention:
        return True

    canon_meta = CANONICAL_TAXONOMY.get(triplet.target_entity)
    if canon_meta:
        return any(alias.lower() in ev_norm for alias in canon_meta.get("aliases", []))

    return False

def deduplicate_and_resolve_conflicts(triplets: List[RelationshipTriplet]) -> List[RelationshipTriplet]:
    """
    Deduplicates semantic relationships by canonical entity aliases while strictly preserving:
    1. Exact relation types (BUILT_WITH, IMPLEMENTED_WITH, USES, HAS_TECHNOLOGY, etc. remain distinct).
    2. Meaningful context scopes (relationships anchored in different projects/contexts remain distinct).
    3. Maximum confidence and combined evidence provenance across duplicate alias mentions.
    """
    edge_map: Dict[Tuple[str, str, str, str, str], RelationshipTriplet] = {}

    for t in triplets:
        canon_src, _ = canonicalize_entity(t.source_entity)
        canon_tgt, _ = canonicalize_entity(t.target_entity)

        if not canon_src or not canon_tgt or canon_src.lower() == canon_tgt.lower():
            continue

        if not validate_evidence(t):
            continue

        # Context scope normalization
        ctx_norm = (t.context_entity or "").strip().lower()
        if not ctx_norm and canon_src.lower() != "candidate":
            ctx_norm = canon_src.lower()

        sec_norm = (t.section or "").strip().lower()
        rel_type = t.relation_type.strip().upper()

        # Strict deduplication key: preserves exact relation type and context scope
        key = (
            canon_src.lower(),
            rel_type,
            canon_tgt.lower(),
            ctx_norm,
            sec_norm
        )

        if key in edge_map:
            existing = edge_map[key]

            # Select higher confidence representative
            is_new_higher = t.confidence > existing.confidence
            winner = t if is_new_higher else existing
            other = existing if is_new_higher else t

            conf = max(existing.confidence, t.confidence)

            # Preserve evidence provenance: combine non-redundant evidence texts
            primary_ev = winner.evidence_text.strip()
            secondary_ev = other.evidence_text.strip()
            if secondary_ev and secondary_ev.lower() not in primary_ev.lower():
                merged_evidence = f"{primary_ev} | {secondary_ev}"
            else:
                merged_evidence = primary_ev

            merged_context = winner.context_entity if winner.context_entity else other.context_entity

            edge_map[key] = RelationshipTriplet(
                source_entity=canon_src,
                relation_type=t.relation_type,
                target_entity=canon_tgt,
                section=winner.section,
                context_entity=merged_context,
                evidence_text=merged_evidence,
                confidence=conf,
                extraction_method=winner.extraction_method
            )
        else:
            edge_map[key] = RelationshipTriplet(
                source_entity=canon_src,
                relation_type=t.relation_type,
                target_entity=canon_tgt,
                section=t.section,
                context_entity=t.context_entity,
                evidence_text=t.evidence_text.strip(),
                confidence=t.confidence,
                extraction_method=t.extraction_method
            )

    return list(edge_map.values())


def extract_and_store_relationships_advanced(resume_id, db: Session) -> List[RelationshipTriplet]:
    resume = db.query(Resume).filter(Resume.id == resume_id).first()
    if not resume:
        raise HTTPException(status_code=404, detail="Resume record not found.")

    # Defensive re-sanitization: ensure stored raw_text is completely sanitized
    sanitized_text, meta = privacy_guard.sanitize_text(resume.raw_text)
    if meta["is_sanitized"] and sanitized_text != resume.raw_text:
        resume.raw_text = sanitized_text
        db.flush()

    known_skills = {}
    for alias_lower, canonical in ALIAS_INDEX.items():
        known_skills[alias_lower] = canonical

    # Defensive pre-sanitization before segmenting and relationship extraction
    clean_raw_text, _ = privacy_guard.sanitize_text(resume.raw_text or "")
    segmented = segment_resume_sections(clean_raw_text)
    raw_triplets: List[RelationshipTriplet] = []

    # 1. Collect project blocks from Projects section and any Experience/Internship section
    project_blocks: List[Tuple[Optional[str], Optional[str], List[str], List[str]]] = []
    seen_project_names = set()

    if "projects" in segmented and segmented["projects"].strip():
        for block in chunk_project_blocks(segmented["projects"]):
            title = (block[0] or "").strip().lower()
            if title and title not in seen_project_names:
                seen_project_names.add(title)
                project_blocks.append(block)

    # Also scan EXPERIENCE / WORK EXPERIENCE / PROFESSIONAL EXPERIENCE / INTERNSHIP EXPERIENCE / INDUSTRY EXPERIENCE
    if "experience" in segmented and segmented["experience"].strip():
        for block in chunk_project_blocks(segmented["experience"]):
            title = (block[0] or "").strip()
            body_lines = block[2] or []
            header_techs = block[3] or []
            title_key = title.lower()
            # Keep blocks that have a clear title and either technologies or bullet evidence
            if title and title_key not in seen_project_names and (header_techs or body_lines):
                seen_project_names.add(title_key)
                project_blocks.append(block)

    if project_blocks:
        # Extract and store Project records with P1, P2, P3 identifiers
        extract_and_store_projects(resume_id, db, project_blocks)

        for context_title, header_line, lines, header_technologies in project_blocks:
            # Anchor top-level Candidate -> DEVELOPED -> Project edge
            if context_title and "redact" not in context_title.lower():
                raw_triplets.append(RelationshipTriplet(
                    source_entity="Candidate",
                    relation_type="DEVELOPED",
                    target_entity=context_title,
                    section="Projects",
                    context_entity=context_title,
                    evidence_text=header_line if header_line else (lines[0] if lines else context_title),
                    confidence=0.98,
                    extraction_method="section_structural"
                ))

            # Emit explicit BUILT_WITH edges for technologies parsed from the project header
            if context_title and header_technologies:
                for tech in header_technologies:
                    if not is_same_entity(tech, context_title):
                        raw_triplets.append(RelationshipTriplet(
                            source_entity=context_title,
                            relation_type="BUILT_WITH",
                            target_entity=tech,
                            section="Projects",
                            context_entity=context_title,
                            evidence_text=(header_line or context_title).strip()[:400],
                            confidence=0.98,
                            extraction_method="section_structural"
                        ))

            # Extract technologies explicitly enumerated in the project's header line
            if header_line and context_title:
                # 1. Structural delimited parts
                parts = [p.strip() for p in re.split(r"\s*\|\s*|\s*[\–\—]\s*|\s+--\s+|\s+-\s+", header_line) if p.strip()]
                for part in parts:
                    if is_same_entity(part, context_title) or clean_project_title(part):
                        continue
                    if re.search(r"(?i)\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|\d{4}|patent|published)\b", part):
                        continue
                    raw_triplets.extend(parse_tech_stack_line(part, context_title, "Projects"))

                # 2. Non-overlapping entity extraction across the full header line (e.g., "Landing Page HTML5, CSS3, SVG")
                header_entities = extract_non_overlapping_entities(header_line, known_skills)
                for canon_ent, _, _ in header_entities:
                    if (
                        not is_same_entity(canon_ent, context_title)
                        and canon_ent.lower() not in ["github", "gitlab", "general", "unknown", "redacted"]
                        and not clean_project_title(canon_ent)
                    ):
                        raw_triplets.append(RelationshipTriplet(
                            source_entity=context_title,
                            relation_type="BUILT_WITH",
                            target_entity=canon_ent,
                            section="Projects",
                            context_entity=context_title,
                            evidence_text=header_line.strip()[:400],
                            confidence=0.98,
                            extraction_method="section_structural"
                        ))

            LINK_OR_REPO_LINE_PATTERN = re.compile(
                r"^(?:github|gitlab|bitbucket|live\s+demo|demo|view\s+code|repo|repository|deployed|website|link|url)\b|github\s+live\s+demo",
                flags=re.IGNORECASE
            )

            for line in lines:
                clean_l = line.strip()
                if not clean_l or LINK_OR_REPO_LINE_PATTERN.search(clean_l):
                    continue
                if any(re.search(pref, line) for pref in TECH_STACK_PREFIXES):
                    raw_triplets.extend(parse_tech_stack_line(line, context_title, "Projects"))
                else:
                    raw_triplets.extend(parse_linguistic_sentence(line, context_title, "Projects", known_skills))

    # ONLY Projects section is assessable for interviews
    # Experience section is NOT processed (unless INCLUDE_EXPERIENCE config is enabled)

    final_triplets = deduplicate_and_resolve_conflicts(raw_triplets)

    # Filter out redaction markers and sanitize all relationship evidence
    clean_triplets: List[RelationshipTriplet] = []
    for trip in final_triplets:
        src_lower = trip.source_entity.lower()
        tgt_lower = trip.target_entity.lower()
        if any(rm.lower() in src_lower or rm.lower() in tgt_lower for rm in ALL_REDACTION_MARKERS):
            continue
        if "redact" in src_lower or "redact" in tgt_lower:
            continue
        clean_ev, _ = privacy_guard.sanitize_text(trip.evidence_text or "")
        clean_triplets.append(RelationshipTriplet(
            source_entity=trip.source_entity,
            relation_type=trip.relation_type,
            target_entity=trip.target_entity,
            section=trip.section,
            context_entity=trip.context_entity,
            evidence_text=clean_ev.strip(),
            confidence=trip.confidence,
            extraction_method=trip.extraction_method
        ))

    db.query(Relationship).filter(
        Relationship.resume_id == resume.id,
        Relationship.extraction_method != "baseline_rule"
    ).delete(synchronize_session=False)

    for trip in clean_triplets:
        db.add(Relationship(
            resume_id=resume.id,
            source_entity=trip.source_entity,
            relation_type=trip.relation_type,
            target_entity=trip.target_entity,
            section=trip.section,
            context_entity=trip.context_entity,
            evidence_text=trip.evidence_text,
            confidence=trip.confidence,
            extraction_method=trip.extraction_method
        ))

    db.commit()
    return clean_triplets