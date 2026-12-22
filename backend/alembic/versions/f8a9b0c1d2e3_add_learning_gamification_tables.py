"""add_learning_gamification_tables

Creates normalized tables, check constraints, and anti-repetition/idempotency
indexes for Module L0 (Personalised Learning & Gamification).

Revision ID: f8a9b0c1d2e3
Revises: e1b2c3d4f5a6
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql


revision: str = "f8a9b0c1d2e3"
down_revision: Union[str, Sequence[str], None] = "e1b2c3d4f5a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(table_name: str) -> bool:
    conn = op.get_bind()
    return table_name in inspect(conn).get_table_names()


def upgrade() -> None:
    """Create learning profile, weakness, task queue, attempt, EXP, activity, and badge tables."""
    if not _has_table("user_learning_profiles"):
        op.create_table(
            "user_learning_profiles",
            sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("exp_balance", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("current_streak", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("longest_streak", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("streak_cycle_id", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("last_activity_local_date", sa.Date(), nullable=True),
            sa.Column("user_timezone", sa.String(length=64), nullable=False, server_default="Asia/Kolkata"),
            sa.Column("auto_streak_protection", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("user_id"),
            sa.CheckConstraint("exp_balance >= 0", name="ck_user_learning_profiles_exp_non_negative"),
            sa.CheckConstraint("current_streak >= 0", name="ck_user_learning_profiles_streak_non_negative"),
        )

    if not _has_table("user_weaknesses"):
        op.create_table(
            "user_weaknesses",
            sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("skill_id", sa.Integer(), nullable=False),
            sa.Column("subtopic_key", sa.String(length=100), nullable=False),
            sa.Column("subtopic_display", sa.String(length=120), nullable=False),
            sa.Column("source_session_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("last_source_session_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("baseline_difficulty", sa.Integer(), nullable=False, server_default="2"),
            sa.Column("baseline_score", sa.Float(), nullable=False),
            sa.Column("latest_score", sa.Float(), nullable=False),
            sa.Column("severity_score", sa.Float(), nullable=False),
            sa.Column("priority_score", sa.Float(), nullable=False),
            sa.Column("identified_gaps", sa.JSON(), nullable=False),
            sa.Column("occurrence_count", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("status", sa.String(length=30), nullable=False, server_default="OPEN"),
            sa.Column("last_practiced_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["skill_id"], ["skills.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["source_session_id"], ["interview_sessions.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["last_source_session_id"], ["interview_sessions.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "skill_id", "subtopic_key", name="uq_user_weaknesses_user_skill_subtopic"),
        )
        op.create_index("ix_user_weaknesses_user_id", "user_weaknesses", ["user_id"], unique=False)
        op.create_index("ix_user_weaknesses_skill_id", "user_weaknesses", ["skill_id"], unique=False)
        op.create_index("ix_user_weaknesses_source_session_id", "user_weaknesses", ["source_session_id"], unique=False)
        op.create_index("ix_user_weaknesses_user_status_priority", "user_weaknesses", ["user_id", "status", "priority_score"], unique=False)

    if not _has_table("daily_learning_tasks"):
        op.create_table(
            "daily_learning_tasks",
            sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("weakness_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("skill_id", sa.Integer(), nullable=False),
            sa.Column("queue_position", sa.Integer(), nullable=False),
            sa.Column("step_index", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("task_family", sa.String(length=50), nullable=False),
            sa.Column("task_type", sa.String(length=50), nullable=False, server_default="micro_explanation"),
            sa.Column("subtopic_key", sa.String(length=100), nullable=False),
            sa.Column("target_project", sa.String(length=150), nullable=True),
            sa.Column("difficulty", sa.Integer(), nullable=False, server_default="2"),
            sa.Column("source", sa.String(length=20), nullable=False, server_default="baseline"),
            sa.Column("source_question_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("slot_status", sa.String(length=20), nullable=False, server_default="READY"),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("title", sa.String(length=200), nullable=False),
            sa.Column("concept_brief", sa.Text(), nullable=False),
            sa.Column("prompt_text", sa.Text(), nullable=False),
            sa.Column("expected_key_points", sa.JSON(), nullable=False),
            sa.Column("normalized_hash", sa.String(length=64), nullable=False),
            sa.Column("embedding", sa.JSON(), nullable=True),
            sa.Column("embedding_model", sa.String(length=100), nullable=True),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="PENDING"),
            sa.Column("last_attempt_score", sa.Float(), nullable=True),
            sa.Column("attempts_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_local_date", sa.Date(), nullable=True),
            sa.Column("idempotency_key", sa.String(length=128), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["weakness_id"], ["user_weaknesses.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["skill_id"], ["skills.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_learning_tasks_user_status_pos", "daily_learning_tasks", ["user_id", "status", "queue_position"], unique=False)
        op.create_index("ix_learning_tasks_user_skill_family", "daily_learning_tasks", ["user_id", "skill_id", "task_family", "completed_at"], unique=False)
        op.create_index("ix_learning_tasks_user_hash", "daily_learning_tasks", ["user_id", "normalized_hash"], unique=False)
        op.create_index(
            "ix_learning_tasks_user_idem",
            "daily_learning_tasks",
            ["user_id", "idempotency_key"],
            unique=True,
            postgresql_where=sa.text("idempotency_key IS NOT NULL"),
        )

    if not _has_table("learning_task_attempts"):
        op.create_table(
            "learning_task_attempts",
            sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("attempt_number", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("user_response", sa.Text(), nullable=False),
            sa.Column("score", sa.Float(), nullable=False),
            sa.Column("passed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("feedback", sa.Text(), nullable=False),
            sa.Column("missing_points", sa.JSON(), nullable=False),
            sa.Column("evaluator_provider", sa.String(length=50), nullable=True),
            sa.Column("idempotency_key", sa.String(length=128), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["task_id"], ["daily_learning_tasks.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_learning_task_attempts_task_id", "learning_task_attempts", ["task_id"], unique=False)
        op.create_index("ix_learning_task_attempts_user_id", "learning_task_attempts", ["user_id"], unique=False)
        op.create_index(
            "ix_task_attempts_user_idem",
            "learning_task_attempts",
            ["user_id", "idempotency_key"],
            unique=True,
            postgresql_where=sa.text("idempotency_key IS NOT NULL"),
        )

    if not _has_table("exp_transactions"):
        op.create_table(
            "exp_transactions",
            sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("delta_exp", sa.Integer(), nullable=False),
            sa.Column("balance_after", sa.Integer(), nullable=False),
            sa.Column("tx_type", sa.String(length=40), nullable=False),
            sa.Column("reference_id", sa.String(length=128), nullable=True),
            sa.Column("idempotency_key", sa.String(length=128), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("idempotency_key", name="uq_exp_transactions_idempotency_key"),
            sa.CheckConstraint("balance_after >= 0", name="ck_exp_transactions_balance_non_negative"),
        )
        op.create_index("ix_exp_transactions_user_created", "exp_transactions", ["user_id", "created_at"], unique=False)

    if not _has_table("learning_daily_activity"):
        op.create_table(
            "learning_daily_activity",
            sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("activity_local_date", sa.Date(), nullable=False),
            sa.Column("activity_type", sa.String(length=20), nullable=False),
            sa.Column("streak_cycle_id", sa.Integer(), nullable=False),
            sa.Column("streak_day_number", sa.Integer(), nullable=False),
            sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("exp_delta", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["task_id"], ["daily_learning_tasks.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "activity_local_date", name="uq_learning_daily_activity_user_date"),
        )

    if not _has_table("user_badges"):
        op.create_table(
            "user_badges",
            sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("badge_code", sa.String(length=80), nullable=False),
            sa.Column("badge_name", sa.String(length=120), nullable=False),
            sa.Column("category", sa.String(length=30), nullable=False),
            sa.Column("context_key", sa.String(length=128), nullable=False),
            sa.Column("metadata_json", sa.JSON(), nullable=False),
            sa.Column("awarded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "badge_code", "context_key", name="uq_user_badges_user_code_context"),
        )
        op.create_index("ix_user_badges_user_id", "user_badges", ["user_id"], unique=False)


def downgrade() -> None:
    """Drop all Module L0 learning & gamification tables in reverse dependency order."""
    for table_name in [
        "user_badges",
        "learning_daily_activity",
        "exp_transactions",
        "learning_task_attempts",
        "daily_learning_tasks",
        "user_weaknesses",
        "user_learning_profiles",
    ]:
        if _has_table(table_name):
            op.drop_table(table_name)
