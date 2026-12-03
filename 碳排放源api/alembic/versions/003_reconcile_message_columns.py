"""Ensure Message JSON columns exist in databases with partial migrations."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "003_reconcile_message_columns"
down_revision = "002_result_separation"
branch_labels = None
depends_on = None


def _add_if_missing(bind, column: str) -> None:
    columns = {item["name"] for item in inspect(bind).get_columns("messages")}
    if column not in columns:
        op.add_column("messages", sa.Column(column, sa.JSON(), nullable=True))


def upgrade() -> None:
    bind = op.get_bind()
    _add_if_missing(bind, "display_result")
    _add_if_missing(bind, "verification_record")


def downgrade() -> None:
    # Do not remove columns or data automatically from a production database.
    pass
