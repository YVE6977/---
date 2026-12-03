"""Store frontend display results separately from backend verification records."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "002_result_separation"
down_revision = "001_initial_schema"
branch_labels = None
depends_on = None


def _add_if_missing(bind, table: str, column: str) -> None:
    columns = {item["name"] for item in inspect(bind).get_columns(table)}
    if column not in columns:
        op.add_column(table, sa.Column(column, sa.JSON(), nullable=True))


def upgrade() -> None:
    bind = op.get_bind()
    _add_if_missing(bind, "messages", "display_result")
    _add_if_missing(bind, "messages", "verification_record")
    _add_if_missing(bind, "emission_sources", "display_result")
    _add_if_missing(bind, "emission_sources", "verification_record")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    for table, column in (
        ("emission_sources", "verification_record"),
        ("emission_sources", "display_result"),
        ("messages", "verification_record"),
        ("messages", "display_result"),
    ):
        if column in {item["name"] for item in inspector.get_columns(table)}:
            op.drop_column(table, column)
