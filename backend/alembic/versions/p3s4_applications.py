"""Applications to hosted roles and public job pages (P3-S4).

Revision ID: p3s4_applications
Revises: p3s6_company_agent
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "p3s4_applications"
down_revision: str | Sequence[str] | None = "p3s6_company_agent"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _stamps() -> list[sa.Column]:
    return [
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
    ]


def upgrade() -> None:
    op.create_table(
        "job_public_pages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("token", sa.String(length=32), nullable=False),
        *_stamps(),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name=op.f("fk_job_public_pages_job_id_jobs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_public_pages")),
        sa.UniqueConstraint("job_id", name=op.f("uq_job_public_pages_job_id")),
        sa.UniqueConstraint("token", name=op.f("uq_job_public_pages_token")),
    )
    op.create_table(
        "role_applications",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("role_id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("profile_id", sa.Uuid(), nullable=True),
        sa.Column("introduction_id", sa.Uuid(), nullable=True),
        sa.Column(
            "made_introduction", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("review_status", sa.String(length=32), server_default="new", nullable=False),
        sa.Column("resume_source", sa.String(length=32), nullable=False),
        sa.Column("tailored_resume_id", sa.Uuid(), nullable=True),
        sa.Column("file_key", sa.Text(), nullable=True),
        sa.Column("file_name", sa.Text(), nullable=True),
        sa.Column("content_type", sa.String(length=200), nullable=True),
        sa.Column("consent_text", sa.Text(), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("opened_by", sa.Uuid(), nullable=True),
        sa.Column("review_status_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_status_by", sa.Uuid(), nullable=True),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("withdrawn_reason", sa.String(length=32), nullable=True),
        *_stamps(),
        sa.CheckConstraint(
            "state IN ('submitted', 'withdrawn')", name=op.f("ck_role_applications_state_valid")
        ),
        sa.CheckConstraint(
            "review_status IN ('new', 'reviewing', 'interview', 'rejected', 'offer')",
            name=op.f("ck_role_applications_review_status_valid"),
        ),
        sa.CheckConstraint(
            "resume_source IN ('tailored', 'primary')",
            name=op.f("ck_role_applications_resume_source_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["role_id"],
            ["roles.id"],
            name=op.f("fk_role_applications_role_id_roles"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_role_applications_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name=op.f("fk_role_applications_job_id_jobs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["profiles.id"],
            name=op.f("fk_role_applications_profile_id_profiles"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["introduction_id"],
            ["introductions.id"],
            name=op.f("fk_role_applications_introduction_id_introductions"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tailored_resume_id"],
            ["tailored_resumes.id"],
            name=op.f("fk_role_applications_tailored_resume_id_tailored_resumes"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["opened_by"],
            ["users.id"],
            name=op.f("fk_role_applications_opened_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["review_status_by"],
            ["users.id"],
            name=op.f("fk_role_applications_review_status_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_role_applications")),
    )
    op.create_index(
        "uq_role_applications_profile_id_job_id",
        "role_applications",
        ["profile_id", "job_id"],
        unique=True,
        postgresql_where=sa.text("profile_id IS NOT NULL"),
    )
    op.create_index("ix_role_applications_role_id_state", "role_applications", ["role_id", "state"])
    op.create_index(
        "ix_role_applications_organization_id", "role_applications", ["organization_id"]
    )


def downgrade() -> None:
    op.drop_table("role_applications")
    op.drop_table("job_public_pages")
