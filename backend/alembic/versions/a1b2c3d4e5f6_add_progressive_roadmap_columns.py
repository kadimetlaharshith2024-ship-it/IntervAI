"""add_progressive_roadmap_columns

Revision ID: b2c3d4e5f6a7
Revises: 63f09405081e
Create Date: 2026-12-25 17:35:00.000000

Adds persistent progressive-roadmap columns without deleting any user data:
- user_learning_profiles.roadmap_displayed_days (default 100)
- user_weaknesses.generation_status (PENDING/GENERATED/FAILED)
- daily_learning_tasks.assigned_day (nullable, permanent once assigned, partial unique index)
- daily_learning_tasks.content_status (PENDING/PARAGRAPHS_GENERATING/PARAGRAPHS_READY/QUESTIONS_GENERATING/READY/FAILED)
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b2c3d4e5f6a7"
down_revision: Union[str, Sequence[str], None] = "63f09405081e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "user_learning_profiles",
        sa.Column(
            "roadmap_displayed_days",
            sa.Integer(),
            nullable=False,
            server_default="100",
        ),
    )
    op.add_column(
        "user_weaknesses",
        sa.Column(
            "generation_status",
            sa.String(length=20),
            nullable=False,
            server_default="PENDING",
        ),
    )
    op.add_column(
        "daily_learning_tasks",
        sa.Column("assigned_day", sa.Integer(), nullable=True),
    )
    op.add_column(
        "daily_learning_tasks",
        sa.Column(
            "content_status",
            sa.String(length=30),
            nullable=False,
            server_default="PENDING",
        ),
    )
    op.create_index(
        "uq_learning_tasks_user_assigned_day",
        "daily_learning_tasks",
        ["user_id", "assigned_day"],
        unique=True,
        postgresql_where=sa.text("assigned_day IS NOT NULL"),
    )

    # Backfill content_status based on existing generated content (non-destructive)
    op.execute(
        """
        UPDATE daily_learning_tasks
        SET content_status = CASE
            WHEN source = 'gemini'
                 AND length(trim(coalesce(teaching_paragraph_1, ''))) > 0
                 AND json_array_length(coalesce(mcq_questions::json, '[]'::json)) = 3
            THEN 'READY'
            WHEN source = 'gemini_lesson'
                 AND length(trim(coalesce(teaching_paragraph_1, ''))) > 0
            THEN 'PARAGRAPHS_READY'
            ELSE 'PENDING'
        END
        """
    )

    # Backfill weakness generation_status for weaknesses that already produced tasks
    op.execute(
        """
        UPDATE user_weaknesses w
        SET generation_status = 'GENERATED'
        WHERE EXISTS (
            SELECT 1 FROM daily_learning_tasks t
            WHERE t.weakness_id = w.id
        )
        """
    )

    # Non-destructive backfill for existing accounts:
    # 1. Preserve ALL COMPLETED tasks sequentially as Day 1..K.
    # 2. Keep ACTIVE/head task up to max(3, K + 1) allocated; leave further future PENDING tasks
    #    in backlog (assigned_day = NULL) so they allocate progressively Day N -> Day N+1.
    op.execute(
        """
        WITH completed_ranked AS (
            SELECT
                id,
                user_id,
                ROW_NUMBER() OVER (
                    PARTITION BY user_id
                    ORDER BY completed_at ASC NULLS LAST, queue_position ASC, created_at ASC
                ) AS day_num
            FROM daily_learning_tasks
            WHERE status = 'COMPLETED'
        )
        UPDATE daily_learning_tasks t
        SET assigned_day = c.day_num
        FROM completed_ranked c
        WHERE t.id = c.id
        """
    )

    op.execute(
        """
        WITH user_completed_counts AS (
            SELECT user_id, COUNT(*) AS done_count
            FROM daily_learning_tasks
            WHERE status = 'COMPLETED'
            GROUP BY user_id
        ),
        open_ranked AS (
            SELECT
                t.id,
                t.user_id,
                COALESCE(ucc.done_count, 0) AS done_count,
                ROW_NUMBER() OVER (
                    PARTITION BY t.user_id
                    ORDER BY
                        CASE WHEN t.status = 'ACTIVE' THEN 0 ELSE 1 END,
                        t.queue_position ASC,
                        t.created_at ASC
                ) AS open_rank
            FROM daily_learning_tasks t
            LEFT JOIN user_completed_counts ucc ON ucc.user_id = t.user_id
            WHERE t.status IN ('ACTIVE', 'PENDING')
        )
        UPDATE daily_learning_tasks t
        SET assigned_day = o.done_count + o.open_rank
        FROM open_ranked o
        WHERE t.id = o.id
          AND o.done_count + o.open_rank <= GREATEST(3, o.done_count + 1)
        """
    )


def downgrade() -> None:
    op.drop_index("uq_learning_tasks_user_assigned_day", table_name="daily_learning_tasks")
    op.drop_column("daily_learning_tasks", "content_status")
    op.drop_column("daily_learning_tasks", "assigned_day")
    op.drop_column("user_weaknesses", "generation_status")
    op.drop_column("user_learning_profiles", "roadmap_displayed_days")
