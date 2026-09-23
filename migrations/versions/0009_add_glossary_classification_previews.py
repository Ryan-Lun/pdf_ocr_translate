"""add SQL-backed glossary classification previews"""
from __future__ import annotations

from alembic import op

from app.services import job_store, state

revision = "0009_glossary_classification_previews"
down_revision = "0008_glossary_classification"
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
    for table in (
        job_store.GlossaryClassificationPreviewRecord.__table__,
        job_store.GlossaryClassificationPreviewItemRecord.__table__,
    ):
        table.create(bind=bind, checkfirst=True)


def downgrade() -> None:
    bind = op.get_bind()
    _configure_schema(bind)
    job_store.GlossaryClassificationPreviewItemRecord.__table__.drop(bind=bind, checkfirst=True)
