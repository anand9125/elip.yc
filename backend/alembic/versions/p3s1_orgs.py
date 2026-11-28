"""Companies: organization profile, decision and closing columns; org_invitations.

Revision ID: p3s1_orgs
Revises: p2s3_tailoring
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "p3s1_orgs"
down_revision: str | Sequence[str] | None = "p2s3_tailoring"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column("organizations", sa.Column("description", sa.Text(), nullable=True))
    op.add_column("organizations", sa.Column("note", sa.Text(), nullable=True))
    op.add_column(
        "organizations",
        sa.Column(
            "allow_any_email_domain", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    op.add_column("organizations", sa.Column("decision_reason", sa.Text(), nullable=True))
    op.add_column("organizations", sa.Column("decided_at", _TS, nullable=True))
    op.add_column("organizations", sa.Column("rejected_at", _TS, nullable=True))
    op.add_column("organizations", sa.Column("closed_at", _TS, nullable=True))
    op.create_table(
        "org_invitations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("invited_by", sa.Uuid(), nullable=True),
        sa.Column("expires_at", _TS, nullable=False),
        sa.Column("accepted_at", _TS, nullable=True),
        sa.Column("accepted_by", sa.Uuid(), nullable=True),
        sa.Column("revoked_at", _TS, nullable=True),
        sa.Column("created_at", _TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", _TS, server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_org_invitations_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_org_invitations")),
    )
    op.create_index("ix_org_invitations_organization_id", "org_invitations", ["organization_id"])
    op.create_index("ix_org_invitations_email", "org_invitations", ["email"])


def downgrade() -> None:
    op.drop_index("ix_org_invitations_email", table_name="org_invitations")
    op.drop_index("ix_org_invitations_organization_id", table_name="org_invitations")
    op.drop_table("org_invitations")
    for name in (
        "closed_at",
        "rejected_at",
        "decided_at",
        "decision_reason",
        "allow_any_email_domain",
        "note",
        "description",
    ):
        op.drop_column("organizations", name)
