"""Initialize or additively upgrade the application schema."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def _has_table(bind, name: str) -> bool:
    return name in inspect(bind).get_table_names()


def _has_column(bind, table: str, name: str) -> bool:
    return any(column["name"] == name for column in inspect(bind).get_columns(table))


def _add_column_if_missing(bind, table: str, name: str, column_type) -> None:
    if _has_table(bind, table) and not _has_column(bind, table, name):
        op.add_column(table, sa.Column(name, column_type, nullable=True))


def _create_indexes(bind) -> None:
    inspector = inspect(bind)
    existing = {
        index["name"]
        for table in inspector.get_table_names()
        for index in inspector.get_indexes(table)
    }
    indexes = (
        ("ix_messages_session_id", "messages", ["session_id"]),
        ("ix_assessments_session_id", "assessments", ["session_id"]),
        ("ix_emission_sources_assessment_id", "emission_sources", ["assessment_id"]),
        ("ix_emission_sources_iso_category", "emission_sources", ["iso_category"]),
        ("ix_emission_sources_ghg_scope", "emission_sources", ["ghg_scope"]),
        ("ix_knowledge_files_file_type", "knowledge_files", ["file_type"]),
        ("ix_knowledge_files_status", "knowledge_files", ["status"]),
    )
    for name, table, columns in indexes:
        if name not in existing and _has_table(bind, table):
            op.create_index(name, table, columns, unique=False)


def upgrade() -> None:
    bind = op.get_bind()

    if not _has_table(bind, "sessions"):
        op.create_table(
            "sessions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    if not _has_table(bind, "messages"):
        op.create_table(
            "messages",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("session_id", sa.Integer(), sa.ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("role", sa.String(length=50), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
    if not _has_table(bind, "assessments"):
        op.create_table(
            "assessments",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("session_id", sa.Integer(), sa.ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("status", sa.String(length=50), nullable=False),
            sa.Column("result", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("session_id", name="uq_assessments_session_id"),
        )
    if not _has_table(bind, "emission_sources"):
        op.create_table(
            "emission_sources",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("assessment_id", sa.Integer(), sa.ForeignKey("assessments.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("category", sa.String(length=100), nullable=False),
            sa.Column("iso_category", sa.String(length=150), nullable=True),
            sa.Column("iso_reasoning", sa.Text(), nullable=True),
            sa.Column("iso_confidence", sa.Float(), nullable=True),
            sa.Column("ghg_scope", sa.String(length=50), nullable=True),
            sa.Column("ghg_scope3_category", sa.String(length=255), nullable=True),
            sa.Column("ghg_reasoning", sa.Text(), nullable=True),
            sa.Column("ghg_confidence", sa.Float(), nullable=True),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("reasoning", sa.Text(), nullable=True),
            sa.Column("confidence", sa.Float(), nullable=True),
            sa.Column("activity_data", sa.JSON(), nullable=True),
            sa.Column("pending_items", sa.JSON(), nullable=True),
            sa.Column("evidence", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
    if not _has_table(bind, "knowledge_stores"):
        op.create_table(
            "knowledge_stores",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("vector_store_id", sa.String(length=255), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("vector_store_id", name="uq_knowledge_stores_vector_store_id"),
        )
    if not _has_table(bind, "knowledge_files"):
        op.create_table(
            "knowledge_files",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("original_filename", sa.String(length=255), nullable=False),
            sa.Column("file_type", sa.String(length=10), nullable=False),
            sa.Column("file_size", sa.Integer(), nullable=False),
            sa.Column("original_path", sa.String(length=1024), nullable=False),
            sa.Column("processed_path", sa.String(length=1024), nullable=True),
            sa.Column("openai_file_id", sa.String(length=255), nullable=True),
            sa.Column("vector_store_id", sa.String(length=255), nullable=True),
            sa.Column("status", sa.String(length=20), nullable=False),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )

    # Additive upgrade for databases created before Stage 6/7.
    _add_column_if_missing(bind, "emission_sources", "iso_category", sa.String(length=150))
    _add_column_if_missing(bind, "emission_sources", "iso_reasoning", sa.Text())
    _add_column_if_missing(bind, "emission_sources", "iso_confidence", sa.Float())
    _add_column_if_missing(bind, "emission_sources", "ghg_scope", sa.String(length=50))
    _add_column_if_missing(bind, "emission_sources", "ghg_scope3_category", sa.String(length=255))
    _add_column_if_missing(bind, "emission_sources", "ghg_reasoning", sa.Text())
    _add_column_if_missing(bind, "emission_sources", "ghg_confidence", sa.Float())
    _add_column_if_missing(bind, "emission_sources", "activity_data", sa.JSON())
    _add_column_if_missing(bind, "emission_sources", "pending_items", sa.JSON())
    _add_column_if_missing(bind, "emission_sources", "evidence", sa.JSON())
    _create_indexes(bind)


def downgrade() -> None:
    # The initial revision has no safe automatic downgrade for existing data.
    pass
