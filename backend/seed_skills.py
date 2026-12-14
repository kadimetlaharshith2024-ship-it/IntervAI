#!/usr/bin/env python
"""
Seed skills and skill_aliases tables from skill_aliases.yaml and canonicalizer taxonomy.
This script is idempotent - can be run multiple times safely.
"""
import sys
sys.path.insert(0, 'C:/Users/kadim/OneDrive/Desktop/IntervAI/backend')

import yaml
import re
from pathlib import Path
from app.core.database import SessionLocal
from app.models.skill import Skill, SkillAlias

# Load YAML aliases
YAML_PATH = Path(__file__).parent / "app" / "resources" / "skill_aliases.yaml"

def load_yaml_aliases():
    with open(YAML_PATH, 'r', encoding='utf-8') as f:
        data = yaml.safe_load(f)
    return data.get('skill_aliases', {})

# Canonical taxonomy from canonicalizer (merged with YAML)
CANONICAL_TAXONOMY = {
    # Languages
    "Java": {"category": "Language", "aliases": ["java", "core java", "java 8", "java 11", "java 17", "java 21"]},
    "Python": {"category": "Language", "aliases": ["python", "python3", "python 3", "py"]},
    "JavaScript": {"category": "Language", "aliases": ["javascript", "js", "ecmascript", "vanilla javascript"]},
    "TypeScript": {"category": "Language", "aliases": ["typescript", "ts"]},
    "C++": {"category": "Language", "aliases": ["c++", "cpp"]},
    "C": {"category": "Language", "aliases": ["c language", "c"]},
    "C#": {"category": "Language", "aliases": ["c#", "csharp", "c-sharp"]},
    "Go": {"category": "Language", "aliases": ["go", "golang"]},
    "Rust": {"category": "Language", "aliases": ["rust"]},
    "SQL": {"category": "Language", "aliases": ["sql", "structured query language"]},
    "HTML": {"category": "Language", "aliases": ["html"]},
    "HTML5": {"category": "Frontend", "aliases": ["html5", "html 5"]},
    "CSS": {"category": "Language", "aliases": ["css"]},
    "CSS3": {"category": "Frontend", "aliases": ["css3", "css 3"]},
    
    # Frameworks & Runtimes
    "Spring Boot": {"category": "Framework", "aliases": ["spring boot", "springboot", "spring-boot"]},
    "Spring Framework": {"category": "Framework", "aliases": ["spring framework", "spring core", "spring"]},
    "Spring Security": {"category": "Framework", "aliases": ["spring security", "spring-security"]},
    "Spring Data JPA": {"category": "Framework", "aliases": ["spring data jpa", "jpa", "spring data"]},
    "Hibernate": {"category": "Framework", "aliases": ["hibernate", "hibernate orm"]},
    "JDBC": {"category": "Backend", "aliases": ["jdbc", "java database connectivity"]},
    "React": {"category": "Framework", "aliases": ["react", "react.js", "reactjs", "react js"]},
    "Next.js": {"category": "Framework", "aliases": ["next.js", "nextjs", "next js"]},
    "Node.js": {"category": "Runtime", "aliases": ["node.js", "nodejs", "node js", "node"]},
    "Express.js": {"category": "Framework", "aliases": ["express", "express.js", "expressjs"]},
    "FastAPI": {"category": "Framework", "aliases": ["fastapi", "fast api"]},
    "Django": {"category": "Framework", "aliases": ["django", "django rest framework", "drf"]},
    "Flask": {"category": "Framework", "aliases": ["flask"]},
    "Tailwind CSS": {"category": "Framework", "aliases": ["tailwind", "tailwind css", "tailwindcss"]},
    ".NET": {"category": "Framework", "aliases": [".net", "dotnet", ".net core", "asp.net"]},
    
    # Databases & Storage
    "PostgreSQL": {"category": "Database", "aliases": ["postgresql", "postgres", "psql", "postgre sql"]},
    "MySQL": {"category": "Database", "aliases": ["mysql", "my sql", "my-sql"]},
    "MongoDB": {"category": "Database", "aliases": ["mongodb", "mongo", "mongo db"]},
    "Redis": {"category": "Database", "aliases": ["redis"]},
    "Elasticsearch": {"category": "Database", "aliases": ["elasticsearch", "elastic search", "elk"]},
    "SQLite": {"category": "Database", "aliases": ["sqlite", "sqlite3"]},
    
    # Cloud & DevOps
    "Docker": {"category": "Tool/DevOps", "aliases": ["docker", "dockerized", "docker-compose"]},
    "Kubernetes": {"category": "Tool/DevOps", "aliases": ["kubernetes", "k8s"]},
    "Vercel": {"category": "Cloud Platform", "aliases": ["vercel"]},
    "Netlify": {"category": "Cloud Platform", "aliases": ["netlify"]},
    "Render": {"category": "Cloud Platform", "aliases": ["render"]},
    "AWS": {"category": "Cloud Platform", "aliases": ["aws", "amazon web services"]},
    "Google Cloud Platform": {"category": "Cloud Platform", "aliases": ["gcp", "google cloud", "google cloud platform"]},
    "Microsoft Azure": {"category": "Cloud Platform", "aliases": ["azure", "microsoft azure"]},
    "Git": {"category": "Tool/DevOps", "aliases": ["git"]},
    "GitHub": {"category": "Tool/DevOps", "aliases": ["github"]},
    "VS Code": {"category": "Tool/DevOps", "aliases": ["vs code", "vscode", "visual studio code"]},
    "Postman": {"category": "Tool/DevOps", "aliases": ["postman"]},
    "Linux": {"category": "Tool/DevOps", "aliases": ["linux", "ubuntu"]},
    "Maven": {"category": "Tool/DevOps", "aliases": ["maven", "apache maven"]},
    "Vite": {"category": "Tool/DevOps", "aliases": ["vite", "vitejs", "vite.js"]},
    
    # AI & ML
    "Generative AI": {"category": "AI/ML", "aliases": ["generative ai", "genai", "gen ai"]},
    "Prompt Engineering": {"category": "AI/ML", "aliases": ["prompt engineering", "prompt design"]},
    "Hugging Face": {"category": "AI/ML", "aliases": ["hugging face", "huggingface", "hugging-face", "transformers"]},
    "PyTorch": {"category": "AI/ML", "aliases": ["pytorch", "torch"]},
    "TensorFlow": {"category": "AI/ML", "aliases": ["tensorflow", "tf"]},
    "Scikit-Learn": {"category": "AI/ML", "aliases": ["scikit-learn", "sklearn"]},
    "LangChain": {"category": "AI/ML", "aliases": ["langchain"]},
    "LlamaIndex": {"category": "AI/ML", "aliases": ["llamaindex", "llama-index"]},
    
    # Core CS Concepts & Architecture
    "Data Structures & Algorithms": {"category": "Core Concept", "aliases": ["data structures & algorithms", "data structures and algorithms", "dsa", "data structures", "algorithms"]},
    "OOP": {"category": "Core Concept", "aliases": ["oop", "oops", "object oriented programming", "object-oriented programming"]},
    "DBMS": {"category": "Core Concept", "aliases": ["dbms", "database management system", "database management systems", "rdbms"]},
    "Computer Networks": {"category": "Core Concept", "aliases": ["computer networks", "computer networking", "networking", "cn"]},
    "Operating Systems": {"category": "Core Concept", "aliases": ["operating systems", "operating system", "os"]},
    "System Design": {"category": "Core Concept", "aliases": ["system design"]},
    "REST APIs": {"category": "Core Concept", "aliases": ["rest api", "rest apis", "restful api", "restful apis", "rest", "restful"]},
    "JWT": {"category": "Core Concept", "aliases": ["jwt", "json web token", "json web tokens"]},
    "OAuth2": {"category": "Core Concept", "aliases": ["oauth", "oauth2", "oauth 2.0"]},
    "Microservices": {"category": "Core Concept", "aliases": ["microservices", "microservice architecture"]},
    
    # Additional from YAML - Web Frameworks
    "Vue": {"category": "Framework", "aliases": ["vue", "vue.js", "vuejs", "vue js"]},
    "Angular": {"category": "Framework", "aliases": ["angular", "angularjs", "angular js"]},
    "Svelte": {"category": "Framework", "aliases": ["svelte", "sveltekit"]},
    "Express.js": {"category": "Framework", "aliases": ["express", "express.js", "expressjs"]},
    "NestJS": {"category": "Framework", "aliases": ["nestjs", "nest js"]},
    "GraphQL": {"category": "Framework", "aliases": ["graphql", "gql"]},
    "REST": {"category": "Core Concept", "aliases": ["rest", "rest api", "restful"]},
    "gRPC": {"category": "Framework", "aliases": ["grpc"]},
    "WebSocket": {"category": "Framework", "aliases": ["websocket", "websockets", "ws"]},
    
    # Databases
    "DynamoDB": {"category": "Database", "aliases": ["dynamodb", "dynamo"]},
    "Cassandra": {"category": "Database", "aliases": ["cassandra"]},
    "SQL Server": {"category": "Database", "aliases": ["sql server", "mssql", "t-sql"]},
    "MariaDB": {"category": "Database", "aliases": ["mariadb"]},
    
    # Cloud & DevOps
    "GCP": {"category": "Cloud Platform", "aliases": ["gcp", "google cloud", "google cloud platform"]},
    "Azure": {"category": "Cloud Platform", "aliases": ["azure", "microsoft azure"]},
    "Terraform": {"category": "Tool/DevOps", "aliases": ["terraform", "tf"]},
    "Ansible": {"category": "Tool/DevOps", "aliases": ["ansible"]},
    "Jenkins": {"category": "Tool/DevOps", "aliases": ["jenkins"]},
    "GitLab CI": {"category": "Tool/DevOps", "aliases": ["gitlab ci", "gitlab"]},
    "GitHub Actions": {"category": "Tool/DevOps", "aliases": ["github actions", "gh actions"]},
    "CircleCI": {"category": "Tool/DevOps", "aliases": ["circleci"]},
    "ArgoCD": {"category": "Tool/DevOps", "aliases": ["argocd", "argo"]},
    "Helm": {"category": "Tool/DevOps", "aliases": ["helm"]},
    "Prometheus": {"category": "Tool/DevOps", "aliases": ["prometheus"]},
    "Grafana": {"category": "Tool/DevOps", "aliases": ["grafana"]},
    "ELK": {"category": "Tool/DevOps", "aliases": ["elk", "elasticsearch", "logstash", "kibana"]},
    "Kafka": {"category": "Tool/DevOps", "aliases": ["kafka", "apache kafka"]},
    "RabbitMQ": {"category": "Tool/DevOps", "aliases": ["rabbitmq", "rabbit"]},
    
    # Testing
    "JUnit": {"category": "Testing", "aliases": ["junit", "junit 5", "junit5"]},
    "TestNG": {"category": "Testing", "aliases": ["testng"]},
    "PyTest": {"category": "Testing", "aliases": ["pytest", "py.test"]},
    "Jest": {"category": "Testing", "aliases": ["jest"]},
    "Mocha": {"category": "Testing", "aliases": ["mocha"]},
    "Cypress": {"category": "Testing", "aliases": ["cypress"]},
    "Playwright": {"category": "Testing", "aliases": ["playwright"]},
    "Selenium": {"category": "Testing", "aliases": ["selenium"]},
    "JMeter": {"category": "Testing", "aliases": ["jmeter"]},
    
    # Architecture & Patterns
    "Event-Driven": {"category": "Architecture", "aliases": ["event-driven", "event driven architecture"]},
    "CQRS": {"category": "Architecture", "aliases": ["cqrs"]},
    "Event Sourcing": {"category": "Architecture", "aliases": ["event sourcing"]},
    "Domain-Driven Design": {"category": "Architecture", "aliases": ["domain-driven design", "ddd"]},
    "Clean Architecture": {"category": "Architecture", "aliases": ["clean architecture"]},
    "Hexagonal Architecture": {"category": "Architecture", "aliases": ["hexagonal architecture", "ports and adapters"]},
    "SOLID": {"category": "Core Concept", "aliases": ["solid", "solid principles"]},
    "Design Patterns": {"category": "Core Concept", "aliases": ["design patterns", "gof patterns"]},
    
    # Data Structures & Algorithms
    "Data Structures": {"category": "Core Concept", "aliases": ["data structures", "ds"]},
    "Algorithms": {"category": "Core Concept", "aliases": ["algorithms", "algo"]},
    "Big O": {"category": "Core Concept", "aliases": ["big o", "big-o", "time complexity", "space complexity"]},
    
    # Security
    "OAuth": {"category": "Security", "aliases": ["oauth", "oauth2", "oauth 2.0"]},
    "JWT": {"category": "Security", "aliases": ["jwt", "json web token"]},
    "OIDC": {"category": "Security", "aliases": ["oidc", "openid connect"]},
    "SAML": {"category": "Security", "aliases": ["saml"]},
    "RBAC": {"category": "Security", "aliases": ["rbac", "role-based access control"]},
    "ABAC": {"category": "Security", "aliases": ["abac", "attribute-based access control"]},
    "Encryption": {"category": "Security", "aliases": ["encryption", "aes", "rsa", "tls", "ssl", "https"]},
    "Hashing": {"category": "Security", "aliases": ["hashing", "bcrypt", "argon2", "pbkdf2"]},
    
    # CI/CD
    "CI/CD": {"category": "DevOps", "aliases": ["ci/cd", "ci cd", "continuous integration", "continuous deployment", "continuous delivery"]},
    "Pipeline": {"category": "DevOps", "aliases": ["pipeline", "build pipeline", "deployment pipeline"]},
    
    # Version Control
    "Git": {"category": "Tool/DevOps", "aliases": ["git", "github", "gitlab", "bitbucket", "svn"]},
}

def normalize_alias(alias: str) -> str:
    """Normalize an alias: lowercase, trim, collapse whitespace, unify separators."""
    cleaned = alias.lower().strip()
    cleaned = re.sub(r'[\s\-_./]+', ' ', cleaned)
    cleaned = re.sub(r'\s+', ' ', cleaned)
    return cleaned

def deduplicate_aliases(aliases_list):
    """Deduplicate aliases after normalization."""
    seen = set()
    result = []
    for alias in aliases_list:
        norm = normalize_alias(alias)
        if norm and norm not in seen:
            seen.add(norm)
            result.append(norm)
    return result

def seed_skills_and_aliases():
    db = SessionLocal()
    try:
        # First, clean up the skills table - remove duplicates and junk
        print("Cleaning up skills table...")
        
        # Get all skills
        skills = db.query(Skill).all()
        print(f"Current skills count: {len(skills)}")
        
        # Build a map of normalized canonical_name -> skill_id (keep first occurrence)
        seen = {}
        to_delete = []
        for skill in skills:
            norm = skill.canonical_name.lower().strip()
            norm = norm.replace('_', ' ').replace('-', ' ')
            norm = ' '.join(norm.split())
            if norm in seen:
                to_delete.append(skill.id)
            else:
                seen[norm] = skill.id
        
        # Also remove obvious junk (entries with weird characters, very long names, etc.)
        for skill in skills:
            if skill.id in to_delete:
                continue
            name = skill.canonical_name
            if any(c in name for c in ['�', '(cid', 'nnnnnnnn', '%', 'Mentored', 'Junior Engineer', 'StartupXYZ', '%', 'Postgre SQL', 'Rag ', 'spaCy', 'LLM APIs', 'Cloud Architecture']):
                to_delete.append(skill.id)
            elif len(name) > 100:
                to_delete.append(skill.id)
            elif name.startswith('(') or name.startswith('20') or name.startswith('nnnn'):
                to_delete.append(skill.id)
        
        if to_delete:
            print(f"Deleting {len(to_delete)} junk/duplicate skills...")
            for sid in to_delete:
                db.query(Skill).filter(Skill.id == sid).delete()
            db.commit()
        
        # Track all aliases we've added in this session (including DB pre-existing)
        added_aliases = set()
        
        # Load existing aliases from DB to avoid duplicates
        existing_aliases = db.query(SkillAlias.alias).all()
        for (alias,) in existing_aliases:
            added_aliases.add(alias.lower())
        
        # Now rebuild the canonical skills from our taxonomy
        print("Seeding canonical skills from taxonomy...")
        skill_name_to_id = {}
        
        # First pass: ensure all canonical skills exist
        for canonical_name, metadata in CANONICAL_TAXONOMY.items():
            category = metadata["category"]
            aliases = metadata.get("aliases", [])
            aliases = deduplicate_aliases(aliases)
            
            # Check if skill exists (case-insensitive)
            existing = db.query(Skill).filter(Skill.canonical_name.ilike(canonical_name)).first()
            if existing:
                skill_id = existing.id
                # Update category if needed
                if existing.category != category:
                    existing.category = category
            else:
                new_skill = Skill(canonical_name=canonical_name, category=category)
                db.add(new_skill)
                db.flush()
                skill_id = new_skill.id
            
            skill_name_to_id[canonical_name] = skill_id
            
            # Add aliases - check in-memory set to avoid duplicates
            for alias in aliases:
                norm_alias = alias  # already normalized
                if norm_alias not in added_aliases:
                    new_alias = SkillAlias(alias=norm_alias, skill_id=skill_id)
                    db.add(new_alias)
                    added_aliases.add(norm_alias.lower())
        
        db.flush()  # Flush taxonomy aliases first
        
        # Second pass: process YAML aliases
        print("Processing YAML aliases...")
        yaml_aliases = load_yaml_aliases()
        for canonical_name, aliases_list in yaml_aliases.items():
            # Find the skill_id for this canonical name
            skill_id = None
            # Try exact match first
            for name, sid in skill_name_to_id.items():
                if name.lower() == canonical_name.lower():
                    skill_id = sid
                    break
            
            # If not found, try to find in DB
            if skill_id is None:
                existing = db.query(Skill).filter(Skill.canonical_name.ilike(canonical_name)).first()
                if existing:
                    skill_id = existing.id
                    skill_name_to_id[canonical_name] = skill_id
            
            if skill_id is None:
                print(f"  WARNING: Canonical skill '{canonical_name}' not found in taxonomy, skipping aliases")
                continue
            
            # Deduplicate YAML aliases too
            aliases_list = deduplicate_aliases(aliases_list)
            for alias in aliases_list:
                norm_alias = normalize_alias(alias)
                if norm_alias and norm_alias not in added_aliases:
                    new_alias = SkillAlias(alias=norm_alias, skill_id=skill_id)
                    db.add(new_alias)
                    added_aliases.add(norm_alias.lower())
        
        db.commit()
        print("Seeding complete!")
        
        # Print stats
        skill_count = db.query(Skill).count()
        alias_count = db.query(SkillAlias).count()
        print(f"Total skills: {skill_count}")
        print(f"Total aliases: {alias_count}")
        
    except Exception as e:
        db.rollback()
        print(f"Error: {e}")
        raise
    finally:
        db.close()

if __name__ == "__main__":
    seed_skills_and_aliases()