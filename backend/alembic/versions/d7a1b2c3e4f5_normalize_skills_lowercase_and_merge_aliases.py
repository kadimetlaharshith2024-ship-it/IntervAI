"""normalize_skills_lowercase_and_merge_aliases

Enforces D7 lowercase canonical_name matching keys, preserves display casing in
display_name, merges compact-key duplicate skill rows via aliases, realigns
misdirected aliases, aligns question_bank_questions.skill to canonical lowercase
keys, and syncs Concept-marked taxonomy entries from CANONICAL_TAXONOMY.

Revision ID: d7a1b2c3e4f5
Revises: 5213dd9dd373
Create Date: 2026-12-21
"""
import json
from collections import defaultdict
from typing import Dict, List, Sequence, Union

from alembic import op
from sqlalchemy import text

from app.core.canonicalizer import (
    CANONICAL_TAXONOMY,
    collapse_skill_key,
    normalize_skill_key,
)


revision: str = "d7a1b2c3e4f5"
down_revision: Union[str, Sequence[str], None] = "5213dd9dd373"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BACKUP_TABLE = "_skill_norm_backup_20261221"


def _save_snapshot(conn) -> None:
    """Persist exact pre-migration state so downgrade() is lossless."""
    conn.execute(text(f"""
        CREATE TABLE {BACKUP_TABLE} (
            table_name TEXT PRIMARY KEY,
            payload JSONB NOT NULL
        )
    """))

    snapshots = {
        "skills": [
            dict(r)
            for r in conn.execute(
                text("SELECT id, canonical_name, display_name, category FROM skills ORDER BY id")
            ).mappings()
        ],
        "skill_aliases": [
            dict(r)
            for r in conn.execute(
                text("SELECT id, alias, skill_id FROM skill_aliases ORDER BY id")
            ).mappings()
        ],
        "resume_skills": [
            {"resume_id": str(r["resume_id"]), "skill_id": r["skill_id"], "extraction_confidence": r["extraction_confidence"]}
            for r in conn.execute(
                text("SELECT resume_id, skill_id, extraction_confidence FROM resume_skills ORDER BY resume_id, skill_id")
            ).mappings()
        ],
        "user_skill_levels": [
            {
                "id": r["id"],
                "user_id": str(r["user_id"]),
                "skill_id": r["skill_id"],
                "level": r["level"],
                "overall_level": r["overall_level"],
                "last_score": r["last_score"],
                "ewma_score": r["ewma_score"],
                "overall_ewma_score": r["overall_ewma_score"],
                "interviews_count": r["interviews_count"],
                "updated_at": r["updated_at"].isoformat() if r["updated_at"] else None,
            }
            for r in conn.execute(
                text(
                    "SELECT id, user_id, skill_id, level, overall_level, last_score, "
                    "ewma_score, overall_ewma_score, interviews_count, updated_at "
                    "FROM user_skill_levels ORDER BY id"
                )
            ).mappings()
        ],
        "question_bank_questions": [
            {"id": str(r["id"]), "skill": r["skill"], "skill_id": r["skill_id"]}
            for r in conn.execute(
                text("SELECT id, skill, skill_id FROM question_bank_questions ORDER BY id")
            ).mappings()
        ],
    }

    for name, rows in snapshots.items():
        conn.execute(
            text(f"INSERT INTO {BACKUP_TABLE} (table_name, payload) VALUES (:name, CAST(:payload AS JSONB))"),
            {"name": name, "payload": json.dumps(rows)},
        )


def _merge_skill_into(conn, source_id: int, keeper_id: int, source_name: str) -> None:
    """Repoint all foreign keys from source_id to keeper_id and record an alias."""
    # 1. question_bank_questions
    conn.execute(
        text("UPDATE question_bank_questions SET skill_id = :keeper WHERE skill_id = :source"),
        {"keeper": keeper_id, "source": source_id},
    )

    # 2. resume_skills (keep higher extraction_confidence on collision)
    src_rs = conn.execute(
        text("SELECT resume_id, extraction_confidence FROM resume_skills WHERE skill_id = :source"),
        {"source": source_id},
    ).mappings().all()
    for row in src_rs:
        existing = conn.execute(
            text("SELECT extraction_confidence FROM resume_skills WHERE resume_id = :rid AND skill_id = :keeper"),
            {"rid": row["resume_id"], "keeper": keeper_id},
        ).scalar()
        if existing is None:
            conn.execute(
                text("UPDATE resume_skills SET skill_id = :keeper WHERE resume_id = :rid AND skill_id = :source"),
                {"keeper": keeper_id, "rid": row["resume_id"], "source": source_id},
            )
        else:
            best_conf = max(float(existing or 0.0), float(row["extraction_confidence"] or 0.0))
            conn.execute(
                text("UPDATE resume_skills SET extraction_confidence = :conf WHERE resume_id = :rid AND skill_id = :keeper"),
                {"conf": best_conf, "rid": row["resume_id"], "keeper": keeper_id},
            )
            conn.execute(
                text("DELETE FROM resume_skills WHERE resume_id = :rid AND skill_id = :source"),
                {"rid": row["resume_id"], "source": source_id},
            )

    # 3. user_skill_levels (preserve overall_level / higher interviews_count on collision)
    src_ul = conn.execute(
        text(
            "SELECT id, user_id, level, overall_level, last_score, ewma_score, "
            "overall_ewma_score, interviews_count FROM user_skill_levels WHERE skill_id = :source"
        ),
        {"source": source_id},
    ).mappings().all()
    for row in src_ul:
        keeper_row = conn.execute(
            text(
                "SELECT id, level, overall_level, overall_ewma_score, interviews_count "
                "FROM user_skill_levels WHERE user_id = :uid AND skill_id = :keeper"
            ),
            {"uid": row["user_id"], "keeper": keeper_id},
        ).mappings().first()
        if keeper_row is None:
            conn.execute(
                text("UPDATE user_skill_levels SET skill_id = :keeper WHERE id = :id"),
                {"keeper": keeper_id, "id": row["id"]},
            )
        else:
            if keeper_row["overall_level"] is None and row["overall_level"] is not None:
                conn.execute(
                    text(
                        "UPDATE user_skill_levels SET overall_level = :ol, overall_ewma_score = :oe "
                        "WHERE id = :id"
                    ),
                    {
                        "ol": row["overall_level"],
                        "oe": row["overall_ewma_score"],
                        "id": keeper_row["id"],
                    },
                )
            conn.execute(
                text("DELETE FROM user_skill_levels WHERE id = :id"),
                {"id": row["id"]},
            )

    # 4. skill_aliases
    conn.execute(
        text("UPDATE skill_aliases SET skill_id = :keeper WHERE skill_id = :source"),
        {"keeper": keeper_id, "source": source_id},
    )

    alias_key = normalize_skill_key(source_name)
    if alias_key:
        exists_alias = conn.execute(
            text("SELECT id FROM skill_aliases WHERE LOWER(alias) = :alias"),
            {"alias": alias_key},
        ).scalar()
        if exists_alias is None:
            conn.execute(
                text("INSERT INTO skill_aliases (alias, skill_id) VALUES (:alias, :keeper)"),
                {"alias": alias_key, "keeper": keeper_id},
            )

    conn.execute(text("DELETE FROM skills WHERE id = :source"), {"source": source_id})


def upgrade() -> None:
    conn = op.get_bind()

    exists_backup = conn.execute(
        text("SELECT to_regclass(:name)"),
        {"name": f"public.{BACKUP_TABLE}"},
    ).scalar()
    if exists_backup is None:
        _save_snapshot(conn)

    # Build taxonomy category lookup without hardcoding individual skill names
    tax_by_norm: Dict[str, str] = {}
    for canonical, meta in CANONICAL_TAXONOMY.items():
        tax_by_norm[normalize_skill_key(canonical)] = meta["category"]

    # Usage counts determine which duplicate row to keep
    usage_counts: Dict[int, int] = defaultdict(int)
    for row in conn.execute(text("SELECT skill_id, COUNT(*) AS c FROM resume_skills GROUP BY skill_id")):
        usage_counts[row[0]] += row[1]
    for row in conn.execute(
        text("SELECT skill_id, COUNT(*) AS c FROM question_bank_questions WHERE skill_id IS NOT NULL GROUP BY skill_id")
    ):
        usage_counts[row[0]] += row[1]

    skills = [
        dict(r)
        for r in conn.execute(
            text("SELECT id, canonical_name, display_name, category FROM skills ORDER BY id")
        ).mappings()
    ]

    # Group by whitespace-collapsed key to merge spacing variants automatically
    groups: Dict[str, List[dict]] = defaultdict(list)
    for s in skills:
        groups[collapse_skill_key(s["canonical_name"])].append(s)

    kept_skills: List[dict] = []
    for compact_key, members in groups.items():
        if len(members) > 1:
            members.sort(
                key=lambda s: (
                    usage_counts.get(s["id"], 0),
                    " " in s["canonical_name"],
                    -s["id"],
                ),
                reverse=True,
            )
            keeper = members[0]
            for dup in members[1:]:
                _merge_skill_into(conn, dup["id"], keeper["id"], dup["canonical_name"])
            kept_skills.append(keeper)
        else:
            kept_skills.append(members[0])

    # Avoid transient unique-index collisions while lowercasing canonical_name
    for s in kept_skills:
        norm = normalize_skill_key(s["canonical_name"])
        orig_name = s["canonical_name"]
        display = orig_name if orig_name != orig_name.lower() else (s["display_name"] or orig_name)
        category = s["category"]
        if (category or "").strip() == "Concept" and norm in tax_by_norm and tax_by_norm[norm] != "Concept":
            category = tax_by_norm[norm]
        conn.execute(
            text(
                "UPDATE skills SET canonical_name = :norm, display_name = :display, category = :cat "
                "WHERE id = :id"
            ),
            {"norm": norm, "display": display, "cat": category, "id": s["id"]},
        )

    # Realign skill_aliases whose collapsed key matches a canonical skill directly
    # Build the deduplicated map first so updates never collide on the unique alias index
    compact_to_skill_id: Dict[str, int] = {
        collapse_skill_key(s["canonical_name"]): s["id"]
        for s in kept_skills
    }
    aliases = conn.execute(
        text("SELECT id, alias, skill_id FROM skill_aliases ORDER BY id")
    ).mappings().all()
    deduped_aliases: Dict[str, int] = {}
    for a in aliases:
        alias_norm = normalize_skill_key(a["alias"])
        if not alias_norm:
            continue
        target_id = compact_to_skill_id.get(collapse_skill_key(alias_norm), a["skill_id"])
        if alias_norm not in deduped_aliases:
            deduped_aliases[alias_norm] = target_id
        elif collapse_skill_key(alias_norm) in compact_to_skill_id:
            deduped_aliases[alias_norm] = target_id

    conn.execute(text("DELETE FROM skill_aliases"))
    for alias_norm, target_id in sorted(deduped_aliases.items()):
        conn.execute(
            text("INSERT INTO skill_aliases (alias, skill_id) VALUES (:alias, :sid)"),
            {"alias": alias_norm, "sid": target_id},
        )

    # Align question_bank_questions.skill to the lowercase canonical_name of its skill_id
    conn.execute(text("""
        UPDATE question_bank_questions qb
        SET skill = s.canonical_name
        FROM skills s
        WHERE qb.skill_id = s.id
          AND qb.skill IS DISTINCT FROM s.canonical_name
    """))


def downgrade() -> None:
    conn = op.get_bind()

    exists_backup = conn.execute(
        text("SELECT to_regclass(:name)"),
        {"name": f"public.{BACKUP_TABLE}"},
    ).scalar()
    if exists_backup is None:
        raise RuntimeError(f"Backup table {BACKUP_TABLE} not found; cannot safely downgrade.")

    def _load(name: str) -> List[dict]:
        raw = conn.execute(
            text(f"SELECT payload FROM {BACKUP_TABLE} WHERE table_name = :name"),
            {"name": name},
        ).scalar()
        return raw if isinstance(raw, list) else json.loads(raw)

    # Clear dependent tables that were merged, then restore exact snapshots
    conn.execute(text("DELETE FROM skill_aliases"))
    conn.execute(text("DELETE FROM resume_skills"))
    conn.execute(text("DELETE FROM user_skill_levels"))
    conn.execute(text("UPDATE question_bank_questions SET skill_id = NULL"))
    conn.execute(text("DELETE FROM skills"))

    for row in _load("skills"):
        conn.execute(
            text(
                "INSERT INTO skills (id, canonical_name, display_name, category) "
                "VALUES (:id, :canonical_name, :display_name, :category)"
            ),
            row,
        )

    for row in _load("skill_aliases"):
        conn.execute(
            text("INSERT INTO skill_aliases (id, alias, skill_id) VALUES (:id, :alias, :skill_id)"),
            row,
        )

    for row in _load("resume_skills"):
        conn.execute(
            text(
                "INSERT INTO resume_skills (resume_id, skill_id, extraction_confidence) "
                "VALUES (CAST(:resume_id AS UUID), :skill_id, :extraction_confidence)"
            ),
            row,
        )

    for row in _load("user_skill_levels"):
        conn.execute(
            text(
                "INSERT INTO user_skill_levels "
                "(id, user_id, skill_id, level, overall_level, last_score, ewma_score, overall_ewma_score, interviews_count, updated_at) "
                "VALUES (:id, CAST(:user_id AS UUID), :skill_id, :level, :overall_level, :last_score, "
                ":ewma_score, :overall_ewma_score, :interviews_count, CAST(:updated_at AS TIMESTAMPTZ))"
            ),
            row,
        )

    for row in _load("question_bank_questions"):
        conn.execute(
            text(
                "UPDATE question_bank_questions SET skill = :skill, skill_id = :skill_id "
                "WHERE id = CAST(:id AS UUID)"
            ),
            row,
        )

    # Sync PostgreSQL sequences to max restored ID
    for tbl in ("skills", "skill_aliases", "user_skill_levels"):
        conn.execute(text(
            f"SELECT setval(pg_get_serial_sequence('{tbl}', 'id'), COALESCE((SELECT MAX(id) FROM {tbl}), 1))"
        ))

    conn.execute(text(f"DROP TABLE {BACKUP_TABLE}"))
