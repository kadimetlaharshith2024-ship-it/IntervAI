"""add_skill_tier_and_project_question_columns

Adds skills.tier (1=core engineering, 2=hosting/IDEs/markup-styling/VCS tooling),
normalizes tier-2 category labels from CANONICAL_TAXONOMY metadata, and adds
indexed project_question_type + question_family columns on interview_questions.

Revision ID: e1b2c3d4f5a6
Revises: d7a1b2c3e4f5
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect, text

from app.core.canonicalizer import CANONICAL_TAXONOMY, normalize_skill_key
from app.core.config import settings


revision: str = "e1b2c3d4f5a6"
down_revision: Union[str, Sequence[str], None] = "d7a1b2c3e4f5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BACKUP_TABLE = "_skill_tier_backup_20261222"


def _has_table(table_name: str) -> bool:
    conn = op.get_bind()
    return table_name in inspect(conn).get_table_names()


def _has_column(table_name: str, column_name: str) -> bool:
    conn = op.get_bind()
    cols = [c["name"] for c in inspect(conn).get_columns(table_name)]
    return column_name in cols


def _has_index(table_name: str, index_name: str) -> bool:
    conn = op.get_bind()
    idxs = [idx["name"] for idx in inspect(conn).get_indexes(table_name)]
    return index_name in idxs


def upgrade() -> None:
    """Add skill tiering + project question type/family columns reversibly."""
    conn = op.get_bind()

    if _has_table("skills"):
        conn.execute(text(f"DROP TABLE IF EXISTS {BACKUP_TABLE}"))
        conn.execute(
            text(
                f"CREATE TABLE {BACKUP_TABLE} AS "
                "SELECT id, category FROM skills"
            )
        )

        if not _has_column("skills", "tier"):
            op.add_column(
                "skills",
                sa.Column("tier", sa.Integer(), nullable=False, server_default="1"),
            )

        # Sync tier and tier_category from CANONICAL_TAXONOMY metadata
        for canonical, meta in CANONICAL_TAXONOMY.items():
            if int(meta.get("tier") or 1) >= 2:
                norm_key = normalize_skill_key(canonical)
                new_cat = meta.get("tier_category") or meta.get("category")
                conn.execute(
                    text(
                        "UPDATE skills SET tier = 2, category = :cat "
                        "WHERE LOWER(canonical_name) = :key"
                    ),
                    {"cat": new_cat, "key": norm_key},
                )

        # Mark any remaining skills in Tier-2 categories (e.g. Tools, Hosting, IDE/Editor)
        tier2_cats = [c.strip().lower() for c in settings.TIER_2_SKILL_CATEGORIES]
        if tier2_cats:
            rows = conn.execute(text("SELECT id, category FROM skills")).fetchall()
            for row in rows:
                cat_key = (row[1] or "").strip().lower()
                if cat_key in tier2_cats or "vcs" in cat_key or "ide" in cat_key:
                    conn.execute(
                        text("UPDATE skills SET tier = 2 WHERE id = :sid"),
                        {"sid": row[0]},
                    )

    if _has_table("interview_questions"):
        if not _has_column("interview_questions", "project_question_type"):
            op.add_column(
                "interview_questions",
                sa.Column("project_question_type", sa.String(length=60), nullable=True),
            )
        if not _has_column("interview_questions", "question_family"):
            op.add_column(
                "interview_questions",
                sa.Column("question_family", sa.String(length=50), nullable=True),
            )
        if not _has_index("interview_questions", "idx_questions_project_family"):
            op.create_index(
                "idx_questions_project_family",
                "interview_questions",
                ["resume_id", "target_project", "question_family", "created_at"],
                unique=False,
            )


def downgrade() -> None:
    """Restore original skill categories and drop added columns/indexes."""
    conn = op.get_bind()

    if _has_table("interview_questions"):
        if _has_index("interview_questions", "idx_questions_project_family"):
            op.drop_index("idx_questions_project_family", table_name="interview_questions")
        if _has_column("interview_questions", "question_family"):
            op.drop_column("interview_questions", "question_family")
        if _has_column("interview_questions", "project_question_type"):
            op.drop_column("interview_questions", "project_question_type")

    if _has_table("skills"):
        if _has_table(BACKUP_TABLE):
            conn.execute(
                text(
                    f"UPDATE skills s SET category = b.category "
                    f"FROM {BACKUP_TABLE} b WHERE s.id = b.id"
                )
            )
            conn.execute(text(f"DROP TABLE IF EXISTS {BACKUP_TABLE}"))
        if _has_column("skills", "tier"):
            op.drop_column("skills", "tier")
