"""People: resume parse status, error, time, prompt version and grounding drops.

Revision ID: p1s3_resume_parse_status
Revises: 0001
Create Date: 2026-11-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "p1s3_resume_parse_status"
down_revision: str | Sequence[str] | None = "p1s4_llm_cache"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "resumes",
        sa.Column("parse_status", sa.String(length=32), server_default="pending", nullable=False),
    )
    op.add_column("resumes", sa.Column("parse_error", sa.Text(), nullable=True))
    op.add_column("resumes", sa.Column("parsed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("resumes", sa.Column("parse_prompt_version", sa.String(length=64), nullable=True))
    op.add_column(
        "resumes",
        sa.Column("grounding_drops", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_check_constraint(
        op.f("ck_resumes_parse_status_valid"),
        "resumes",
        "parse_status IN ('pending', 'parsing', 'done', 'failed')",
    )
    op.create_index("ix_resumes_profile_id_sha256", "resumes", ["profile_id", "sha256"])
    # Rows that already hold a parse (the seeded fixtures) are done.
    op.execute(
        "UPDATE resumes SET parse_status = 'done', parsed_at = updated_at "
        "WHERE parsed_json IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_index("ix_resumes_profile_id_sha256", table_name="resumes")
    op.drop_constraint(op.f("ck_resumes_parse_status_valid"), "resumes", type_="check")
    for column in (
        "grounding_drops",
        "parse_prompt_version",
        "parsed_at",
        "parse_error",
        "parse_status",
    ):
        op.drop_column("resumes", column)
