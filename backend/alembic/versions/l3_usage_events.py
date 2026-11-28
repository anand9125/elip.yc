"""Usage events for the per-person and per-organization paid-action limits (L3).

Revision ID: l3_usage_events
Revises: p3s4_applications
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "l3_usage_events"
down_revision: str | Sequence[str] | None = "p3s4_applications"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "usage_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("organization_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_usage_events_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"],
            name=op.f("fk_usage_events_organization_id_organizations"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_usage_events")),
    )  # fmt: skip
    op.create_index(
        "ix_usage_events_user_action", "usage_events", ["user_id", "action", "created_at"]
    )
    op.create_index(
        "ix_usage_events_org_action", "usage_events", ["organization_id", "action", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_usage_events_org_action", table_name="usage_events")
    op.drop_index("ix_usage_events_user_action", table_name="usage_events")
    op.drop_table("usage_events")
