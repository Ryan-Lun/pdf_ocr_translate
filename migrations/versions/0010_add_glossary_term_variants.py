from __future__ import annotations

"""add SQL-backed approved glossary term variants"""

from alembic import op
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.services import job_store, state

revision = "0010_glossary_term_variants"
down_revision = "0009_glossary_classification_previews"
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
    with Session(bind=bind) as session:
        session.query(job_store.DepartmentGlossaryEntryRecord).filter(
            job_store.DepartmentGlossaryEntryRecord.validation_type == "reference_only"
        ).update({"validation_type": "lexical_required"}, synchronize_session=False)
        session.commit()
    job_store.DepartmentGlossaryTermVariantRecord.__table__.create(bind=bind, checkfirst=True)
    from app.services.translation_post_edit import _REQUIRED_GLOSSARY_VARIANTS
    now = job_store.utcnow()
    with Session(bind=bind) as session:
        entries = session.scalars(
            select(job_store.DepartmentGlossaryEntryRecord)
            .where(job_store.DepartmentGlossaryEntryRecord.validation_type == "lexical_required")
        ).all()
        for entry in entries:
            for variant in _REQUIRED_GLOSSARY_VARIANTS.get(str(entry.target_term or "").casefold(), ()):
                exists = session.scalar(
                    select(job_store.DepartmentGlossaryTermVariantRecord.id)
                    .where(job_store.DepartmentGlossaryTermVariantRecord.entry_id == int(entry.id))
                    .where(job_store.DepartmentGlossaryTermVariantRecord.approved_variant == variant)
                )
                if exists is None:
                    session.add(job_store.DepartmentGlossaryTermVariantRecord(
                        entry_id=int(entry.id), library_id=int(entry.library_id),
                        source_lang=entry.source_lang, target_lang=entry.target_lang,
                        approved_variant=variant, status="approved",
                        reviewed_by_work_id="migration:0010", reviewed_at=now,
                        created_at=now, updated_at=now,
                    ))
        session.commit()


def downgrade() -> None:
    bind = op.get_bind()
    _configure_schema(bind)
    job_store.DepartmentGlossaryTermVariantRecord.__table__.drop(bind=bind, checkfirst=True)
