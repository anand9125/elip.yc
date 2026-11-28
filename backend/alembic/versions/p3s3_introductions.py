"""Companies: introductions (P3-S3): note, decline reason, dates, withdrawal,
one open request per pair, and an anonymised row survives account deletion.

Revision ID: p3s3_introductions
Revises: p2s3_tailoring
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "p3s3_introductions"
down_revision: str | Sequence[str] | None = "p2s3_tailoring"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("introductions", sa.Column("note", sa.Text(), nullable=True))
    op.add_column("introductions", sa.Column("decline_reason", sa.Text(), nullable=True))
    op.add_column(
        "introductions", sa.Column("introduced_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "introductions", sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "introductions", sa.Column("withdrawn_reason", sa.String(length=32), nullable=True)
    )
    op.add_column(
        "introductions", sa.Column("show_again_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.alter_column("introductions", "profile_id", existing_type=sa.Uuid(), nullable=True)
    op.drop_constraint("fk_introductions_profile_id_profiles", "introductions", type_="foreignkey")
    op.create_foreign_key(
        "fk_introductions_profile_id_profiles",
        "introductions",
        "profiles",
        ["profile_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.drop_index("uq_introductions_role_id_profile_id", table_name="introductions")
    op.create_index(
        "uq_introductions_role_id_profile_id",
        "introductions",
        ["role_id", "profile_id"],
        unique=True,
        postgresql_where=sa.text("status = 'requested'"),
    )
    op.create_index("ix_introductions_status_expires_at", "introductions", ["status", "expires_at"])


def downgrade() -> None:
    op.drop_index("ix_introductions_status_expires_at", table_name="introductions")
    op.drop_index("uq_introductions_role_id_profile_id", table_name="introductions")
    op.execute("DELETE FROM introductions WHERE profile_id IS NULL")
    op.create_index(
        "uq_introductions_role_id_profile_id",
        "introductions",
        ["role_id", "profile_id"],
        unique=True,
    )
    op.drop_constraint("fk_introductions_profile_id_profiles", "introductions", type_="foreignkey")
    op.create_foreign_key(
        "fk_introductions_profile_id_profiles",
        "introductions",
        "profiles",
        ["profile_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.alter_column("introductions", "profile_id", existing_type=sa.Uuid(), nullable=False)
    for column in (
        "show_again_at",
        "withdrawn_reason",
        "withdrawn_at",
        "introduced_at",
        "decline_reason",
        "note",
    ):
        op.drop_column("introductions", column)
