"""Companies (P3-S2): shortlist build status and shortlist feedback.

Revision ID: p3s2_roles
Revises: p2s3_tailoring
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "p3s2_roles"
down_revision: str | Sequence[str] | None = "p2s3_tailoring"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "shortlists",
        sa.Column("status", sa.String(length=32), server_default="queued", nullable=False),
    )
    op.add_column("shortlists", sa.Column("finished_at", sa.DateTime(timezone=True)))
    op.add_column("shortlists", sa.Column("error", sa.Text()))
    op.add_column("shortlists", sa.Column("cost_usd", sa.Float()))
    op.add_column("shortlists", sa.Column("duration_ms", sa.Integer()))
    op.add_column(
        "shortlists", sa.Column("counts", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )
    # Rows that existed before were finished lists.
    op.execute("UPDATE shortlists SET status = 'done'")
    op.create_check_constraint(
        op.f("ck_shortlists_status_valid"),
        "shortlists",
        "status IN ('queued', 'running', 'done', 'failed')",
    )
    op.create_table(
        "shortlist_feedback",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("role_id", sa.Uuid(), nullable=False),
        sa.Column("profile_id", sa.Uuid(), nullable=False),
        sa.Column("match_id", sa.Uuid(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("verdict", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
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
            "verdict IN ('interested', 'not_a_fit')",
            name=op.f("ck_shortlist_feedback_verdict_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["role_id"],
            ["roles.id"],
            name=op.f("fk_shortlist_feedback_role_id_roles"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["profiles.id"],
            name=op.f("fk_shortlist_feedback_profile_id_profiles"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name=op.f("fk_shortlist_feedback_match_id_matches"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_shortlist_feedback_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_shortlist_feedback")),
    )
    op.create_index(
        "uq_shortlist_feedback_role_id_profile_id",
        "shortlist_feedback",
        ["role_id", "profile_id"],
        unique=True,
    )
    op.create_index("ix_shortlist_feedback_profile_id", "shortlist_feedback", ["profile_id"])


def downgrade() -> None:
    op.drop_index("ix_shortlist_feedback_profile_id", table_name="shortlist_feedback")
    op.drop_index("uq_shortlist_feedback_role_id_profile_id", table_name="shortlist_feedback")
    op.drop_table("shortlist_feedback")
    op.drop_constraint(op.f("ck_shortlists_status_valid"), "shortlists", type_="check")
    for column in ("counts", "duration_ms", "cost_usd", "error", "finished_at", "status"):
        op.drop_column("shortlists", column)
