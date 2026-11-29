"""Tracker: jobs added by hand.

Revision ID: ui2_tracked_applications
Revises: ui1_tracker_stages
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "ui2_tracked_applications"
down_revision: str | Sequence[str] | None = "ui1_tracker_stages"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tracked_applications",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("company", sa.String(length=200), nullable=False),
        sa.Column("role", sa.String(length=200), nullable=False),
        sa.Column("url", sa.String(length=2000), nullable=True),
        sa.Column("stage", sa.String(length=32), nullable=False),
        sa.Column("stage_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "stage IN ('saved', 'ready', 'applied', 'interview', 'offer', 'closed')",
            name=op.f("ck_tracked_applications_stage_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_tracked_applications_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tracked_applications")),
    )
    op.create_index("ix_tracked_applications_user_id", "tracked_applications", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_tracked_applications_user_id", table_name="tracked_applications")
    op.drop_table("tracked_applications")
