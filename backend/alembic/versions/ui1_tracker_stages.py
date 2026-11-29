"""Tracker stages on match feedback: ready, interview, offer, closed.

Revision ID: ui1_tracker_stages
Revises: l3_usage_events
"""

from collections.abc import Sequence

from alembic import op

revision: str = "ui1_tracker_stages"
down_revision: str | Sequence[str] | None = "l3_usage_events"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD = "action IN ('saved', 'dismissed', 'applied', 'not_for_me')"
_NEW = "action IN ('saved', 'dismissed', 'applied', 'not_for_me', 'ready', 'interview', 'offer', 'closed')"
_NAME = "ck_match_feedback_action_valid"


def upgrade() -> None:
    op.drop_constraint(op.f(_NAME), "match_feedback", type_="check")
    op.create_check_constraint(op.f(_NAME), "match_feedback", _NEW)


def downgrade() -> None:
    op.execute(
        "DELETE FROM match_feedback WHERE action IN ('ready', 'interview', 'offer', 'closed')"
    )
    op.drop_constraint(op.f(_NAME), "match_feedback", type_="check")
    op.create_check_constraint(op.f(_NAME), "match_feedback", _OLD)
