"""Company agent and company explanations (P3-S6).

Revision ID: p3s6_company_agent
Revises: p3s5_hires
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "p3s6_company_agent"
down_revision: str | Sequence[str] | None = "p3s5_hires"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _times() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
    ]  # fmt: skip


def upgrade() -> None:
    op.create_table(
        "company_explanations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("role_id", sa.Uuid(), nullable=False),
        sa.Column("profile_id", sa.Uuid(), nullable=False),
        sa.Column("match_id", sa.Uuid(), nullable=True),
        sa.Column("person_version", sa.String(length=64), nullable=False),
        sa.Column("role_hash", sa.String(length=64), nullable=False),
        sa.Column("prompt_version", sa.String(length=64), nullable=True),
        sa.Column("explanation", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        *_times(),
        sa.ForeignKeyConstraint(
            ["role_id"], ["roles.id"],
            name=op.f("fk_company_explanations_role_id_roles"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"], ["profiles.id"],
            name=op.f("fk_company_explanations_profile_id_profiles"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["match_id"], ["matches.id"],
            name=op.f("fk_company_explanations_match_id_matches"), ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_company_explanations")),
    )  # fmt: skip
    op.create_index(
        "uq_company_explanations_role_id_profile_id",
        "company_explanations",
        ["role_id", "profile_id"],
        unique=True,
    )
    op.create_index("ix_company_explanations_profile_id", "company_explanations", ["profile_id"])
    op.create_table(
        "company_conversations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("role_id", sa.Uuid(), nullable=True),
        *_times(),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["conversations.id"],
            name=op.f("fk_company_conversations_conversation_id_conversations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"],
            name=op.f("fk_company_conversations_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["role_id"], ["roles.id"],
            name=op.f("fk_company_conversations_role_id_roles"), ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_company_conversations")),
    )  # fmt: skip
    op.create_index(
        "uq_company_conversations_conversation_id",
        "company_conversations",
        ["conversation_id"],
        unique=True,
    )
    op.create_index(
        "ix_company_conversations_organization_id", "company_conversations", ["organization_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_company_conversations_organization_id", table_name="company_conversations")
    op.drop_index("uq_company_conversations_conversation_id", table_name="company_conversations")
    op.drop_table("company_conversations")
    op.drop_index("ix_company_explanations_profile_id", table_name="company_explanations")
    op.drop_index("uq_company_explanations_role_id_profile_id", table_name="company_explanations")
    op.drop_table("company_explanations")
