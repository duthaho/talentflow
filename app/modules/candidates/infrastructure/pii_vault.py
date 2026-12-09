"""Candidate envelope writes. The caller owns the transaction and case-row lock."""

import json
import logging

from sqlalchemy import event, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.modules.candidates.domain.pii_terms import email_input, name_input, name_tokens
from app.modules.candidates.infrastructure.models import CandidateCase, CandidateDataKey, now_utc
from app.shared.crypto.envelope import associated_data, seal
from app.shared.crypto.ports import KeyDestroyed, PiiIntegrityError, wrap_version

logger = logging.getLogger(__name__)


@event.listens_for(Session, "after_transaction_end")
def clear_deks(session, transaction):
    if transaction.parent is None:
        for key in session.info.pop("pii_deks", {}).values():
            key[:] = b"\0" * len(key)


class CandidatePiiVault:
    def __init__(self, session, key_service=None):
        self.session = session
        request = session.info.get("event_request")
        self.service = (
            key_service
            or session.info.get("key_service")
            or (request.app.state.key_service if request is not None else None)
        )

    def _guard(self, tenant_id):
        request = self.session.info.get("event_request")
        tenant = (
            getattr(request.state, "tenant_id", None) if request is not None else None
        ) or self.session.info.get("tenant_id")
        # Bypass jobs have no request; their caller selects a row then joins its key
        # on BOTH case id and tenant. An API request must always have bound context.
        if (request is not None or tenant is not None) and tenant != tenant_id:
            logger.error("pii.tenant_context_mismatch")
            raise PiiIntegrityError() from None

    def _seal(self, value, key, table, column, tenant, row_id):
        return seal(
            value,
            key,
            aad=associated_data(table=table, column=column, tenant_id=tenant, row_id=row_id),
        )

    def _key(self, record, *, create=False):
        self._guard(record.tenant_id)
        if record.anonymized_at is not None:
            raise KeyDestroyed() from None
        cache = self.session.info.setdefault("pii_deks", {})
        identity = (record.tenant_id, record.id)
        if identity in cache:
            return cache[identity]
        stored = self.session.scalar(
            select(CandidateDataKey).where(
                CandidateDataKey.candidate_case_id == record.id,
                CandidateDataKey.tenant_id == record.tenant_id,
            )
        )
        if stored is None:
            if not create:
                raise PiiIntegrityError() from None
            generated = self.service.generate_dek(record.tenant_id)
            try:
                insert = (
                    pg_insert
                    if self.session.get_bind().dialect.name == "postgresql"
                    else sqlite_insert
                )
                inserted = self.session.scalar(
                    insert(CandidateDataKey)
                    .values(
                        candidate_case_id=record.id,
                        tenant_id=record.tenant_id,
                        wrapped_dek=generated.wrapped,
                        kek_version=wrap_version(generated.wrapped),
                        created_at=now_utc(),
                    )
                    .on_conflict_do_nothing(index_elements=["candidate_case_id"])
                    .returning(CandidateDataKey.candidate_case_id)
                )
                if inserted:
                    cache[identity] = bytearray(generated.plaintext)
                    return cache[identity]
            finally:
                generated.plaintext[:] = b"\0" * len(generated.plaintext)
            stored = self.session.scalar(
                select(CandidateDataKey).where(
                    CandidateDataKey.candidate_case_id == record.id,
                    CandidateDataKey.tenant_id == record.tenant_id,
                )
            )
            if stored is None:
                raise PiiIntegrityError() from None
        cache[identity] = self.service.unwrap_deks(record.tenant_id, [stored.wrapped_dek])[0]
        return cache[identity]

    def add(self, record):
        """All crypto precedes the first candidate flush; no plaintext fallback."""
        self._guard(record.tenant_id)
        generated = self.service.generate_dek(record.tenant_id)
        try:
            self._write_fields(record, generated.plaintext)
            self.session.add(record)
            self.session.flush([record])
            insert = (
                pg_insert if self.session.get_bind().dialect.name == "postgresql" else sqlite_insert
            )
            self.session.execute(
                insert(CandidateDataKey)
                .values(
                    candidate_case_id=record.id,
                    tenant_id=record.tenant_id,
                    wrapped_dek=generated.wrapped,
                    kek_version=wrap_version(generated.wrapped),
                    created_at=now_utc(),
                )
                .on_conflict_do_nothing(index_elements=["candidate_case_id"])
            )
            self.session.info.setdefault("pii_deks", {})[(record.tenant_id, record.id)] = bytearray(
                generated.plaintext
            )
        finally:
            generated.plaintext[:] = b"\0" * len(generated.plaintext)

    def _write_fields(self, record, key):
        indexes = self.service.blind_index(
            record.tenant_id,
            [
                email_input(record.email),
                *(name_input(token) for token in name_tokens(record.first_name, record.last_name)),
            ],
        )
        for column in ("first_name", "last_name", "email"):
            setattr(
                record,
                column + "_enc",
                self._seal(
                    getattr(record, column),
                    key,
                    "candidate_cases",
                    column + "_enc",
                    record.tenant_id,
                    record.id,
                ),
            )
        record.email_bidx, record.name_tokens_bidx = indexes[0], indexes[1:]

    def backfill(self, record):
        self._write_fields(record, self._key(record, create=True))

    def consent(self, consent):
        record = self.lock_case(consent.tenant_id, consent.candidate_case_id)
        if record is None or record.anonymized_at is not None:
            raise KeyDestroyed() from None
        if consent.text is not None:
            consent.text_enc = self._seal(
                consent.text,
                self._key(record, create=True),
                "candidate_consents",
                "text_enc",
                record.tenant_id,
                consent.candidate_case_id,
            )

    def lock_case(self, tenant_id, candidate_id):
        # Select before calling _guard or touching the key service: RLS-hidden rows
        # cannot trigger cross-tenant key calls, even with a caller-supplied id.
        return self.session.scalar(
            select(CandidateCase)
            .where(
                CandidateCase.id == candidate_id,
                CandidateCase.tenant_id == tenant_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    def seal_body(self, *, tenant_id, candidate_id, record_id, body):
        record = self.lock_case(tenant_id, candidate_id)
        if record is None or record.anonymized_at is not None:
            return None
        return self._seal(
            json.dumps(body, ensure_ascii=False, separators=(",", ":")),
            self._key(record, create=True),
            "idempotency_records",
            "body_enc",
            tenant_id,
            record_id,
        )


def mark_subject(session, tenant_id, candidate_id):
    request = session.info.get("event_request")
    if request is not None:
        request.state.pii_subject = (tenant_id, candidate_id)


def commit_candidate(session):
    request = session.info.get("event_request")
    if (
        request is not None
        and getattr(request.state, "pii_subject", None)
        and getattr(request.state, "idempotency_reservation", None)
    ):
        session.flush()
    else:
        session.commit()
