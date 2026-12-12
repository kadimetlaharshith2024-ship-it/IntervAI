"""add_pending_to_review_status_enum

Revision ID: 905af2365dd4
Revises: 04d4b3b329f5
Create Date: 2026-12-12 19:21:59.440399

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '905af2365dd4'
down_revision: Union[str, Sequence[str], None] = '04d4b3b329f5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Add 'pending' to the review_status_enum
    op.execute("ALTER TYPE review_status_enum ADD VALUE 'pending'")


def downgrade() -> None:
    """Downgrade schema."""
    # Note: PostgreSQL doesn't support removing enum values directly
    # This would require recreating the type, which is complex
    # For safety, we don't auto-remove the value on downgrade
    pass
