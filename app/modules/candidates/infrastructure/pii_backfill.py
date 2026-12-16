"""Resumable expand-stage maintenance; case locks serialize every purge/write."""

from sqlalchemy import Column, MetaData, String, Table, Text, exists, null, or_, select
from sqlalchemy.orm import registry

from app.modules.candidates.infrastructure.models import (
    CandidateCase as CurrentCase,
)
from app.modules.candidates.infrastructure.models import (
    CandidateDataKey,
)
from app.modules.candidates.infrastructure.pii_vault import CandidatePiiVault
from app.shared.idempotency import IdempotencyRecord

# Rollout-only mappings: the runtime models never map plaintext. This tool
# reads legacy values and updates only ciphertext/indexes; retire at contract.
_legacy = registry(metadata=MetaData())


def _legacy_table(name):
    # Copy column types/defaults without foreign-key mapper dependencies. These
    # isolated maintenance mappings must also work when imported by the CLI.
    return Table(
        name,
        _legacy.metadata,
        *(
            Column(
                c.name,
                c.type,
                primary_key=c.primary_key,
                nullable=c.nullable,
                default=c.default,
                server_default=c.server_default,
            )
            for c in CurrentCase.metadata.tables[name].columns
        ),
    )


_case = _legacy_table("candidate_cases")
for _name, _size in (("first_name", 100), ("last_name", 100), ("email", 320)):
    _case.append_column(Column(_name, String(_size)))
_consent = _legacy_table("candidate_consents")
_consent.append_column(Column("text", Text))


@_legacy.mapped
class CandidateCase:
    __table__ = _case


@_legacy.mapped
class CandidateConsent:
    __table__ = _consent


def _body_matches():
    return (
        IdempotencyRecord.tenant_id == CandidateCase.tenant_id,
        or_(
            IdempotencyRecord.subject_id == CandidateCase.id,
            (IdempotencyRecord.subject_id.is_(None))
            & (IdempotencyRecord.body["id"].as_string() == CandidateCase.id)
            & (IdempotencyRecord.body["email"].as_string().is_not(None))
            & (IdempotencyRecord.body["first_name"].as_string().is_not(None)),
        ),
    )


def incomplete_cases(tenant_id=None):
    missing = or_(
        CandidateCase.first_name_enc.is_(None),
        CandidateCase.last_name_enc.is_(None),
        CandidateCase.email_enc.is_(None),
        CandidateCase.email_bidx.is_(None),
        CandidateCase.name_tokens_bidx.is_(None),
        ~exists().where(
            CandidateDataKey.candidate_case_id == CandidateCase.id,
            CandidateDataKey.tenant_id == CandidateCase.tenant_id,
        ),
        exists().where(
            CandidateConsent.candidate_case_id == CandidateCase.id,
            CandidateConsent.tenant_id == CandidateCase.tenant_id,
            CandidateConsent.text.is_not(None),
            CandidateConsent.text_enc.is_(None),
        ),
        exists().where(*_body_matches(), IdempotencyRecord.body_enc.is_(None)),
    )
    query = select(CandidateCase).where(CandidateCase.anonymized_at.is_(None), missing)
    return query.where(CandidateCase.tenant_id == tenant_id) if tenant_id else query


def backfill_batch(session, service, *, batch_size=100, tenant_id=None):
    if batch_size < 1:
        raise ValueError("Batch size must be positive")
    records = session.scalars(
        incomplete_cases(tenant_id)
        .order_by(CandidateCase.id)
        .limit(batch_size)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    ).all()
    vault = CandidatePiiVault(session, service)
    for record in records:
        consent = session.scalar(
            select(CandidateConsent).where(
                CandidateConsent.candidate_case_id == record.id,
                CandidateConsent.tenant_id == record.tenant_id,
            )
        )
        if consent is not None:
            vault.consent(consent, text=consent.text)
        bodies = session.scalars(
            select(IdempotencyRecord).where(
                IdempotencyRecord.tenant_id == record.tenant_id,
                or_(
                    IdempotencyRecord.subject_id == record.id,
                    (IdempotencyRecord.subject_id.is_(None))
                    & (IdempotencyRecord.body["id"].as_string() == record.id)
                    & (IdempotencyRecord.body["email"].as_string().is_not(None))
                    & (IdempotencyRecord.body["first_name"].as_string().is_not(None)),
                ),
                IdempotencyRecord.body_enc.is_(None),
            )
        ).all()
        for body in bodies:
            body.subject_id = record.id
            body.body_enc = vault.seal_body(
                tenant_id=record.tenant_id,
                candidate_id=record.id,
                record_id=body.id,
                body=body.body,
            )
            body.body = null()
        # Nested consent/body lookups refresh the locked case; write its fields
        # last so populate_existing cannot discard an unflushed ciphertext.
        vault.backfill(record)
    session.flush()
    return len(records)
