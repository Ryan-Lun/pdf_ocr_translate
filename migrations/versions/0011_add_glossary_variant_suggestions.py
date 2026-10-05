"""store AI glossary variant suggestions in classification previews"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

from app.services import job_store, state

revision = "0011_glossary_variant_suggestions"
down_revision = "0010_glossary_term_variants"
branch_labels = None
depends_on = None


def _configure_schema(bind) -> None:
    if bind.dialect.name == "mssql":
        job_store.configure_database_schema(state.DATABASE_SCHEMA)
        job_store.ensure_database_schema(bind)
    else:
        job_store.configure_database_schema("dbo")


def upgrade() -> None:
    bind = op.get_bind()
    _configure_schema(bind)
    inspector = sa.inspect(bind)
    schema = job_store.inspection_schema(bind)
    columns = {
        column["name"].lower()
        for column in inspector.get_columns(
            "glossary_classification_preview_items", schema=schema
        )
    }
    table = job_store.qualified_table_name(
        "glossary_classification_preview_items", bind
    )
    for column_name in ("suggested_variants_json", "approved_variants_json"):
        if column_name not in columns:
            op.execute(
                sa.text(
                    f"ALTER TABLE {table} ADD {column_name} NVARCHAR(MAX) NULL"
                )
            )


def downgrade() -> None:
    bind = op.get_bind()
    _configure_schema(bind)
    inspector = sa.inspect(bind)
    schema = job_store.inspection_schema(bind)
    columns = {
        column["name"].lower()
        for column in inspector.get_columns(
            "glossary_classification_preview_items", schema=schema
        )
    }
    table = job_store.qualified_table_name(
        "glossary_classification_preview_items", bind
    )
    for column_name in ("approved_variants_json", "suggested_variants_json"):
        if column_name in columns:
            op.execute(sa.text(f"ALTER TABLE {table} DROP COLUMN {column_name}"))
