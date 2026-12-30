"""add_streak_points_and_rewards_tables

Adds streak_points column to user_learning_profiles plus
streak_point_transactions and reward_redemptions tables.

Revision ID: a1b2c3d4e5f7
Revises: b2c3d4e5f6a7
Create Date: 2026-12-30
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql


revision: str = "a1b2c3d4e5f7"
down_revision: Union[str, Sequence[str], None] = "b2c3d4e5f6a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(table_name: str) -> bool:
    conn = op.get_bind()
    return table_name in inspect(conn).get_table_names()


def _has_column(table_name: str, column_name: str) -> bool:
    conn = op.get_bind()
    if table_name not in inspect(conn).get_table_names():
        return False
    cols = [c["name"] for c in inspect(conn).get_columns(table_name)]
    return column_name in cols


def upgrade() -> None:
    if not _has_column("user_learning_profiles", "streak_points"):
        op.add_column(
            "user_learning_profiles",
            sa.Column("streak_points", sa.Integer(), nullable=False, server_default="0"),
        )
        op.create_check_constraint(
            "ck_user_learning_profiles_sp_non_negative",
            "user_learning_profiles",
            "streak_points >= 0",
        )

    if not _has_table("streak_point_transactions"):
        op.create_table(
            "streak_point_transactions",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
            sa.Column(
                "user_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("delta_sp", sa.Integer(), nullable=False),
            sa.Column("balance_after", sa.Integer(), nullable=False),
            sa.Column("tx_type", sa.String(length=40), nullable=False),
            sa.Column("reference_id", sa.String(length=128), nullable=True),
            sa.Column("idempotency_key", sa.String(length=128), nullable=False),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.CheckConstraint("balance_after >= 0", name="ck_sp_transactions_balance_non_negative"),
            sa.UniqueConstraint("idempotency_key", name="uq_sp_transactions_idempotency_key"),
        )
        op.create_index(
            "ix_sp_transactions_user_created",
            "streak_point_transactions",
            ["user_id", "created_at"],
        )

    if not _has_table("reward_redemptions"):
        op.create_table(
            "reward_redemptions",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
            sa.Column(
                "user_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("reward_code", sa.String(length=80), nullable=False),
            sa.Column("reward_name", sa.String(length=120), nullable=False),
            sa.Column("reward_type", sa.String(length=30), nullable=False),
            sa.Column("cost_sp", sa.Integer(), nullable=False),
            sa.Column(
                "redeemed_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.UniqueConstraint("user_id", "reward_code", name="uq_reward_redemptions_user_code"),
        )
        op.create_index(
            "ix_reward_redemptions_user_redeemed",
            "reward_redemptions",
            ["user_id", "redeemed_at"],
        )


def downgrade() -> None:
    if _has_table("reward_redemptions"):
        op.drop_index("ix_reward_redemptions_user_redeemed", table_name="reward_redemptions")
        op.drop_table("reward_redemptions")

    if _has_table("streak_point_transactions"):
        op.drop_index("ix_sp_transactions_user_created", table_name="streak_point_transactions")
        op.drop_table("streak_point_transactions")

    if _has_column("user_learning_profiles", "streak_points"):
        op.drop_constraint(
            "ck_user_learning_profiles_sp_non_negative",
            "user_learning_profiles",
            type_="check",
        )
        op.drop_column("user_learning_profiles", "streak_points")
