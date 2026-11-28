"""Hires: report columns, void status, invoices, invoice counter, append-only ledger,
refund requests and prior-contact claims.

Revision ID: p3s5_hires
Revises: p3s2_roles
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "p3s5_hires"
down_revision: str | Sequence[str] | None = "p3s2_roles"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)
LEDGER_GUARD_FUNCTION = """
CREATE OR REPLACE FUNCTION hire_ledger_append_only() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'hire_ledger is append-only (% refused)', TG_OP;
END;
$$ LANGUAGE plpgsql
"""
LEDGER_GUARD_TRIGGER = """
CREATE TRIGGER hire_ledger_append_only BEFORE UPDATE OR DELETE ON hire_ledger
FOR EACH ROW EXECUTE FUNCTION hire_ledger_append_only()
"""
_OLD = "status IN ('reported', 'invoiced', 'paid', 'refunded', 'waived_prior_contact')"
_NEW = "status IN ('reported', 'invoiced', 'paid', 'refunded', 'waived_prior_contact', 'void')"


def _base() -> list[sa.Column]:  # type: ignore[type-arg]
    return [sa.Column("id", sa.Uuid(), nullable=False)]


def _stamps() -> list[sa.Column]:  # type: ignore[type-arg]
    return [
        sa.Column("created_at", _TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", _TS, server_default=sa.text("now()"), nullable=False),
    ]


def _fk(table: str, col: str, ref: str, ondelete: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [col], [f"{ref}.id"], name=op.f(f"fk_{table}_{col}_{ref}"), ondelete=ondelete
    )


def upgrade() -> None:
    op.alter_column("hires", "introduction_id", nullable=True)
    op.drop_constraint(op.f("ck_hires_status_valid"), "hires", type_="check")
    op.create_check_constraint(op.f("ck_hires_status_valid"), "hires", _NEW)
    op.add_column("hires", sa.Column("organization_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_hires_organization_id_organizations"),
        "hires",
        "organizations",
        ["organization_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index("ix_hires_organization_id", "hires", ["organization_id"])
    for name, type_ in (
        ("role_title", sa.Text()),
        ("hired_role_title", sa.Text()),
        ("introduced_on", sa.Date()),
        ("reported_on", sa.Date()),
        ("reported_by", sa.Uuid()),
        ("paid_on", sa.Date()),
        ("closed_reason", sa.Text()),
        ("anonymised_at", _TS),
    ):
        op.add_column("hires", sa.Column(name, type_, nullable=True))
    op.add_column(
        "hires",
        sa.Column("reported_late", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )

    op.create_table(
        "hire_invoices",
        *_base(),
        sa.Column("hire_id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("number", sa.String(length=32), nullable=False),
        sa.Column("issued_on", sa.Date(), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        *_stamps(),
        _fk("hire_invoices", "hire_id", "hires", "RESTRICT"),
        _fk("hire_invoices", "organization_id", "organizations", "RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hire_invoices")),
        sa.UniqueConstraint("number", name=op.f("uq_hire_invoices_number")),
    )
    op.create_index("uq_hire_invoices_hire_id", "hire_invoices", ["hire_id"], unique=True)
    op.create_index("uq_hire_invoices_year_seq", "hire_invoices", ["year", "seq"], unique=True)
    op.create_index("ix_hire_invoices_organization_id", "hire_invoices", ["organization_id"])

    op.create_table(
        "invoice_sequences",
        *_base(),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("last_number", sa.Integer(), nullable=False),
        *_stamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invoice_sequences")),
    )
    op.create_index("uq_invoice_sequences_year", "invoice_sequences", ["year"], unique=True)

    op.create_table(
        "hire_ledger",
        *_base(),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("hire_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("occurred_on", sa.Date(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        *_stamps(),
        _fk("hire_ledger", "organization_id", "organizations", "RESTRICT"),
        _fk("hire_ledger", "hire_id", "hires", "RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hire_ledger")),
    )
    op.create_index(
        "ix_hire_ledger_organization_id_created_at",
        "hire_ledger",
        ["organization_id", "created_at"],
    )
    op.execute(LEDGER_GUARD_FUNCTION)
    op.execute(LEDGER_GUARD_TRIGGER)

    op.create_table(
        "hire_refund_requests",
        *_base(),
        sa.Column("hire_id", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.String(length=32), nullable=False),
        sa.Column("left_on", sa.Date(), nullable=False),
        sa.Column("reported_on", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("refusal", sa.Text(), nullable=True),
        sa.Column("filed_by", sa.Uuid(), nullable=True),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("decided_at", _TS, nullable=True),
        sa.Column("decision_reason", sa.Text(), nullable=True),
        *_stamps(),
        _fk("hire_refund_requests", "hire_id", "hires", "RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hire_refund_requests")),
    )
    op.create_index("ix_hire_refund_requests_hire_id", "hire_refund_requests", ["hire_id"])

    op.create_table(
        "prior_contact_claims",
        *_base(),
        sa.Column("introduction_id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("contact_on", sa.Date(), nullable=False),
        sa.Column("evidence_text", sa.Text(), nullable=True),
        sa.Column("evidence_file_key", sa.Text(), nullable=True),
        sa.Column("evidence_file_name", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("filed_by", sa.Uuid(), nullable=True),
        sa.Column("filed_on", sa.Date(), nullable=False),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("decided_at", _TS, nullable=True),
        sa.Column("decision_reason", sa.Text(), nullable=True),
        *_stamps(),
        _fk("prior_contact_claims", "introduction_id", "introductions", "CASCADE"),
        _fk("prior_contact_claims", "organization_id", "organizations", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_prior_contact_claims")),
    )
    op.create_index(
        "ix_prior_contact_claims_introduction_id", "prior_contact_claims", ["introduction_id"]
    )
    op.create_index(
        "ix_prior_contact_claims_organization_id", "prior_contact_claims", ["organization_id"]
    )


def downgrade() -> None:
    op.drop_table("prior_contact_claims")
    op.drop_table("hire_refund_requests")
    op.execute("DROP TRIGGER IF EXISTS hire_ledger_append_only ON hire_ledger")
    op.drop_table("hire_ledger")
    op.execute("DROP FUNCTION IF EXISTS hire_ledger_append_only()")
    op.drop_table("invoice_sequences")
    op.drop_table("hire_invoices")
    op.drop_index("ix_hires_organization_id", table_name="hires")
    op.drop_constraint(op.f("fk_hires_organization_id_organizations"), "hires", type_="foreignkey")
    for name in (
        "reported_late",
        "anonymised_at",
        "closed_reason",
        "paid_on",
        "reported_by",
        "reported_on",
        "introduced_on",
        "hired_role_title",
        "role_title",
        "organization_id",
    ):
        op.drop_column("hires", name)
    op.execute("DELETE FROM hires WHERE status = 'void' OR introduction_id IS NULL")
    op.drop_constraint(op.f("ck_hires_status_valid"), "hires", type_="check")
    op.create_check_constraint(op.f("ck_hires_status_valid"), "hires", _OLD)
    op.alter_column("hires", "introduction_id", nullable=False)
