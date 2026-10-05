"""add department glossary classification metadata

Revision ID: 0008_glossary_classification
Revises: 0007_glossary_validation_type
Create Date: 2026-09-22 00:00:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

from app.services import job_store, state


revision = "0008_glossary_classification"
down_revision = "0007_glossary_validation_type"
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
    inspector = inspect(bind)
    schema = job_store.inspection_schema(bind)
    columns = {column["name"].lower() for column in inspector.get_columns("department_glossary_entries", schema=schema)}
    additions = (
        ("classification_source", sa.String(length=20), "legacy"),
        ("classification_status", sa.String(length=30), "not_classified"),
        ("suggested_validation_type", sa.String(length=30), None),
        ("classification_reason", sa.String(length=240), None),
        ("classifier_model", sa.String(length=200), None),
        ("classified_at", sa.DateTime(timezone=True), None),
    )
    for name, column_type, default in additions:
        if name in columns:
            continue
        op.add_column(
            "department_glossary_entries",
            sa.Column(name, column_type, nullable=default is None, server_default=default),
            schema=schema,
        )


def downgrade() -> None:
    bind = op.get_bind()
    _configure_schema(bind)
    inspector = inspect(bind)
    schema = job_store.inspection_schema(bind)
    columns = {column["name"].lower() for column in inspector.get_columns("department_glossary_entries", schema=schema)}
    for name in ("classified_at", "classifier_model", "classification_reason", "suggested_validation_type", "classification_status", "classification_source"):
        if name in columns:
            op.drop_column("department_glossary_entries", name, schema=schema)
