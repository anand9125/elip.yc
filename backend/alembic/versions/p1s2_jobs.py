"""Jobs: board facts, enrichment bookkeeping, dedupe key and duplicate link.

Revision ID: p1s2_jobs
Revises: 0001
Create Date: 2026-11-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "p1s2_jobs"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "jobs",
        sa.Column(
            "source_facts",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column("jobs", sa.Column("enriched_hash", sa.String(length=64), nullable=True))
    op.add_column("jobs", sa.Column("enrichment_version", sa.String(length=64), nullable=True))
    op.add_column("jobs", sa.Column("dedupe_key", sa.String(length=64), nullable=True))
    op.add_column("jobs", sa.Column("duplicate_of", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_jobs_duplicate_of_jobs", "jobs", "jobs", ["duplicate_of"], ["id"], ondelete="SET NULL"
    )
    op.create_index(
        "ix_jobs_open_dedupe_key",
        "jobs",
        ["company_id", "dedupe_key"],
        unique=False,
        postgresql_where=sa.text("closed_at IS NULL"),
    )
    op.create_index("ix_jobs_duplicate_of", "jobs", ["duplicate_of"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_jobs_duplicate_of", table_name="jobs")
    op.drop_index(
        "ix_jobs_open_dedupe_key", table_name="jobs", postgresql_where=sa.text("closed_at IS NULL")
    )
    op.drop_constraint("fk_jobs_duplicate_of_jobs", "jobs", type_="foreignkey")
    op.drop_column("jobs", "duplicate_of")
    op.drop_column("jobs", "dedupe_key")
    op.drop_column("jobs", "enrichment_version")
    op.drop_column("jobs", "enriched_hash")
    op.drop_column("jobs", "source_facts")
