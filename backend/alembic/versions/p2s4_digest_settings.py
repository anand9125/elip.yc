"""Delivery: per-person digest settings (on/off, local hour, time zone) and schedule state.

Revision ID: p2s4_digest_settings
Revises: p1s2_jobs
Create Date: 2026-11-28
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "p2s4_digest_settings"
down_revision: str | Sequence[str] | None = "p1s2_jobs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "digest_settings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("profile_id", sa.Uuid(), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("hour", sa.SmallInteger(), server_default=sa.text("7"), nullable=False),
        sa.Column("timezone", sa.String(length=64), server_default="UTC", nullable=False),
        sa.Column("next_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_enqueued_date", sa.Date(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("hour >= 0 AND hour <= 23", name=op.f("ck_digest_settings_hour_valid")),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["profiles.id"],
            name=op.f("fk_digest_settings_profile_id_profiles"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_digest_settings")),
    )
    op.create_index("uq_digest_settings_profile_id", "digest_settings", ["profile_id"], unique=True)
    op.create_index(
        "ix_digest_settings_enabled_next_due_at", "digest_settings", ["enabled", "next_due_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_digest_settings_enabled_next_due_at", table_name="digest_settings")
    op.drop_index("uq_digest_settings_profile_id", table_name="digest_settings")
    op.drop_table("digest_settings")
