"""Delivery: tailored resume drafting status, grounding drops, one open draft per pair.

Revision ID: p2s3_tailoring
Revises: p2s4_digest_settings
Create Date: 2026-11-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "p2s3_tailoring"
down_revision: str | Sequence[str] | None = "p2s4_digest_settings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tailored_resumes",
        sa.Column("draft_status", sa.String(length=32), server_default="pending", nullable=False),
    )
    op.add_column("tailored_resumes", sa.Column("draft_error", sa.Text(), nullable=True))
    op.add_column(
        "tailored_resumes",
        sa.Column("dropped_edits", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "tailored_resumes", sa.Column("prompt_version", sa.String(length=64), nullable=True)
    )
    op.create_check_constraint(
        op.f("ck_tailored_resumes_draft_status_valid"),
        "tailored_resumes",
        "draft_status IN ('pending', 'running', 'done', 'failed')",
    )
    op.create_index(
        "uq_tailored_resumes_open_draft",
        "tailored_resumes",
        ["profile_id", "job_id"],
        unique=True,
        postgresql_where=sa.text("status = 'draft'"),
    )


def downgrade() -> None:
    op.drop_index("uq_tailored_resumes_open_draft", table_name="tailored_resumes")
    op.drop_constraint(
        op.f("ck_tailored_resumes_draft_status_valid"), "tailored_resumes", type_="check"
    )
    for column in ("prompt_version", "dropped_edits", "draft_error", "draft_status"):
        op.drop_column("tailored_resumes", column)
