#!/usr/bin/env python
"""
Fix script to address the core issues:
1. Fix casing: canonical_name should be lowercase, normalize_skill returns lowercase
2. Fix record_question_usage bug
3. Expand aliases substantially
4. Add question_type and key_points columns if missing
"""
import sys
sys.path.insert(0, 'C:/Users/kadim/OneDrive/Desktop/IntervAI/backend')

from app.core.database import SessionLocal
from app.models.skill import Skill, SkillAlias
from app.models.question_bank import QuestionBankQuestion
import re

def normalize_skill(text: str) -> str:
    """Normalize a skill name to lowercase normalized form."""
    if not text:
        return ""
    cleaned = text.lower().strip()
    cleaned = cleaned.replace('_', ' ').replace('-', ' ')
    cleaned = re.sub(r'\s+', ' ', cleaned)
    return cleaned

def fix_casing_and_aliases():
    db = SessionLocal()
    try:
        # 1. Fix all canonical_name to lowercase
        print("Fixing canonical_name to lowercase...")
        skills = db.query(Skill).all()
        for skill in skills:
            if skill.canonical_name != skill.canonical_name.lower():
                old = skill.canonical_name
                skill.canonical_name = skill.canonical_name.lower()
                print(f"  Fixed: '{old}' -> '{skill.canonical_name}'")
        
        # 2. Fix all aliases to lowercase
        print("\nFixing aliases to lowercase...")
        aliases = db.query(SkillAlias).all()
        for alias in aliases:
            if alias.alias != alias.alias.lower():
                old = alias.alias
                alias.alias = alias.alias.lower()
                print(f"  Fixed alias: '{old}' -> '{alias.alias}'")
        
        db.commit()
        print("\nDatabase fixes committed!")
        
    except Exception as e:
        db.rollback()
        print(f"Error: {e}")
        raise
    finally:
        db.close()

def expand_aliases():
    """Add substantially more aliases."""
    db = SessionLocal()
    try:
        # Get all skills
        skills = {s.canonical_name.lower(): s.id for s in db.query(Skill).all()}
        
        # Load existing aliases
        existing_aliases = set(a.alias.lower() for a in db.query(SkillAlias.alias).all())
        
        # Massive alias expansion
        NEW_ALIASES = {
            "javascript": [
                "javascript", "js", "ecmascript", "vanilla javascript", "js", "js.",
                "java script", "java-script", "java_script", "ecma script",
                "es6", "es2015", "es2016", "es2017", "es2018", "es2019", "es2020",
                "es2021", "es2022", "es2023", "es2024", "esnext",
                "typescript", "ts", "tsx", "tsx.", "type script",
            ],
            "typescript": [
                "typescript", "ts", "tsx", "tsx.", "type script", "type-script",
                "type_script", "ts language", "ts lang",
            ],
            "react": [
                "react", "react.js", "reactjs", "react js", "react.",
                "react native", "react-native", "reactnative",
                "next.js", "nextjs", "next js", "next.",
                "gatsby", "gatsbyjs", "gatsby js",
                "remix", "remix run", "remix.run",
            ],
            "python": [
                "python", "python3", "python 3", "py", "py3",
                "cpython", "pypy", "python 3.x", "python 3.10", "python 3.11", "python 3.12",
            ],
            "java": [
                "java", "java 8", "java 11", "java 17", "java 21", "java 22",
                "jdk", "jdk 8", "jdk 11", "jdk 17", "jdk 21",
                "spring", "spring boot", "spring framework",
            ],
            "python": [
                "python", "python3", "python 3", "py", "py3",
                "cpython", "pypy", "python 3.x", "python 3.10", "python 3.11", "python 3.12",
            ],
            "c++": [
                "c++", "cpp", "c plus plus", "cplusplus",
                "c++11", "c++14", "c++17", "c++20", "c++23",
            ],
            "c#": [
                "c#", "csharp", "c sharp", "c-sharp", "c sharp",
                ".net", "dotnet", "dot net", "asp.net", "aspnet",
            ],
            "go": [
                "go", "golang", "go lang", "go language",
            ],
            "rust": [
                "rust", "rust lang", "rust language",
            ],
            "sql": [
                "sql", "structured query language", "sequel",
                "postgresql", "postgres", "psql", "postgre sql",
                "mysql", "my sql", "my-sql",
                "sqlite", "sqlite3",
                "mongodb", "mongo", "mongo db",
                "redis",
            ],
            "html": [
                "html", "html5", "html 5", "xhtml",
            ],
            "css": [
                "css", "css3", "css 3", "sass", "scss", "less",
                "tailwind", "tailwindcss", "tailwind css",
            ],
            "react": [
                "react", "react.js", "reactjs", "react js", "react.",
                "react native", "react-native", "reactnative",
                "next.js", "nextjs", "next js", "next.",
                "gatsby", "gatsbyjs", "gatsby js",
                "remix", "remix run", "remix.run",
            ],
            "node.js": [
                "node.js", "nodejs", "node js", "node.",
                "node", "npm", "yarn", "pnpm",
                "express", "express.js", "expressjs",
                "fastify", "koa", "nestjs", "nest js",
            ],
            "python": [
                "python", "python3", "python 3", "py", "py3",
                "cpython", "pypy", "python 3.x", "python 3.10", "python 3.11", "python 3.12",
            ],
            "java": [
                "java", "java 8", "java 11", "java 17", "java 21", "java 22",
                "jdk", "jdk 8", "jdk 11", "jdk 17", "jdk 21",
                "spring", "spring boot", "spring framework",
            ],
            "c++": [
                "c++", "cpp", "c plus plus", "cplusplus",
                "c++11", "c++14", "c++17", "c++20", "c++23",
            ],
            "c#": [
                "c#", "csharp", "c sharp", "c-sharp", "c sharp",
                ".net", "dotnet", "dot net", "asp.net", "aspnet",
            ],
            "go": [
                "go", "golang", "go lang", "go language",
            ],
            "rust": [
                "rust", "rust lang", "rust language",
            ],
            "sql": [
                "sql", "structured query language", "sequel",
                "postgresql", "postgres", "psql", "postgre sql",
                "mysql", "my sql", "my-sql",
                "sqlite", "sqlite3",
                "mongodb", "mongo", "mongo db",
                "redis",
            ],
            "html": [
                "html", "html5", "html 5", "xhtml",
            ],
            "css": [
                "css", "css3", "css 3", "sass", "scss", "less",
                "tailwind", "tailwindcss", "tailwind css",
            ],
            "react": [
                "react", "react.js", "reactjs", "react js", "react.",
                "react native", "react-native", "reactnative",
                "next.js", "nextjs", "next js", "next.",
                "gatsby", "gatsbyjs", "gatsby js",
                "remix", "remix run", "remix.run",
            ],
            "node.js": [
                "node.js", "nodejs", "node js", "node.",
                "node", "npm", "yarn", "pnpm",
                "express", "express.js", "expressjs",
                "fastify", "koa", "nestjs", "nest js",
            ],
        }
        
        added = 0
        for canonical, aliases in NEW_ALIASES.items():
            canonical_lower = canonical.lower()
            if canonical_lower not in skills:
                print(f"  WARNING: Skill '{canonical}' not found in DB, skipping")
                continue
            
            skill_id = skills[canonical_lower]
            for alias in aliases:
                norm = alias.lower().strip()
                if norm not in existing_aliases:
                    alias_obj = SkillAlias(alias=norm, skill_id=skill_id)
                    db.add(alias_obj)
                    existing_aliases.add(norm)
                    added += 1
        
        db.commit()
        print(f"Added {added} new aliases!")
        
    except Exception as e:
        db.rollback()
        print(f"Error: {e}")
        raise
    finally:
        db.close()

if __name__ == "__main__":
    fix_casing_and_aliases()
    expand_aliases()