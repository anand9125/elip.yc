"""Auth: remember the requesting IP on each one-time code, for per-IP rate limits.

Revision ID: p1s5_otp_ip_address
Revises: 0001
Create Date: 2026-11-28
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "p1s5_otp_ip_address"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("otp_codes", sa.Column("ip_address", sa.String(length=64), nullable=True))
    op.create_index("ix_otp_codes_ip_address_created_at", "otp_codes", ["ip_address", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_otp_codes_ip_address_created_at", table_name="otp_codes")
    op.drop_column("otp_codes", "ip_address")
