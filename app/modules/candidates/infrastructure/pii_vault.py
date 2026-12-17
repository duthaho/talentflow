"""Candidate envelope writes. The caller owns the transaction and case-row lock."""

import json
import logging

from sqlalchemy import event, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.modules.candidates.domain.pii_terms import email_input, name_input, name_tokens
from app.modules.candidates.infrastructure.models import CandidateCase, CandidateDataKey, now_utc
from app.shared.crypto.envelope import associated_data, open_value, seal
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
        verified = getattr(request.state, "tenant_id", None) if request is not None else None
        bound = self.session.info.get("tenant_id")
        # Request-bound and explicitly bound sessions must agree before any
        # crypto operation. Bypass workers take their tenant from the row.
        contexts = [tenant for tenant in (verified, bound) if tenant is not None]
        if (request is not None and not contexts) or any(
            tenant != tenant_id for tenant in contexts
        ):
            logger.error("pii.tenant_context_mismatch")
            raise PiiIntegrityError() from None

    def _seal(self, value, key, table, column, tenant, row_id):
        return seal(
            value,
            key,
            aad=associated_data(table=table, column=column, tenant_id=tenant, row_id=row_id),
        )

    def _open(self, value, key, table, column, tenant, row_id):
        if value is None:
            raise PiiIntegrityError() from None
        return open_value(
            value,
            key,
            aad=associated_data(table=table, column=column, tenant_id=tenant, row_id=row_id),
        )

    def open_cases(self, tenant_id, rows, *, fields=("first_name", "last_name", "email")):
        """One unwrap per tenant page, retaining keys only in the current UoW."""
        self._guard(tenant_id)
        rows = list(rows)
        if any(row.tenant_id != tenant_id for row in rows):
            logger.error("pii.tenant_context_mismatch")
            raise PiiIntegrityError() from None
        cache = self.session.info.setdefault("pii_deks", {})
        missing = {r.id for r in rows if r.anonymized_at is None and (tenant_id, r.id) not in cache}
        if missing:
            keys = self.session.scalars(
                select(CandidateDataKey).where(
                    CandidateDataKey.tenant_id == tenant_id,
                    CandidateDataKey.candidate_case_id.in_(missing),
                )
            ).all()
            if len(keys) != len(missing):
                logger.error("pii.live_key_missing")
                raise PiiIntegrityError() from None
            unwrapped = self.service.unwrap_deks(tenant_id, [k.wrapped_dek for k in keys])
            if len(unwrapped) != len(keys):
                for key in unwrapped:
                    key[:] = b"\0" * len(key)
                raise PiiIntegrityError() from None
            cache.update(
                ((tenant_id, k.candidate_case_id), raw)
                for k, raw in zip(keys, unwrapped, strict=True)
            )
        result = {}
        for row in rows:
            if row.anonymized_at is not None:
                result[row.id] = dict(
                    first_name="Redacted",
                    last_name="Candidate",
                    email=f"purged+{row.id}@redacted.invalid",
                )
            else:
                result[row.id] = {
                    col: self._open(
                        getattr(row, col + "_enc"),
                        cache[(tenant_id, row.id)],
                        "candidate_cases",
                        col + "_enc",
                        tenant_id,
                        row.id,
                    )
                    for col in fields
                }
        return result

    def open_consent(self, record, consent):
        if record.anonymized_at is not None:
            return None
        self._guard(record.tenant_id)
        if consent.tenant_id != record.tenant_id or consent.candidate_case_id != record.id:
            raise PiiIntegrityError() from None
        return self._open(
            consent.text_enc,
            self._key(record),
            "candidate_consents",
            "text_enc",
            record.tenant_id,
            record.id,
        )

    def open_body(self, record, *, case):
        # The replay caller locks and checks the subject before decrypting.
        self._guard(record.tenant_id)
        if (
            case.id != record.subject_id
            or case.tenant_id != record.tenant_id
            or case.anonymized_at is not None
        ):
            raise PiiIntegrityError() from None
        try:
            key = self._key(case)
        except KeyDestroyed:
            logger.error("pii.live_key_missing")
            raise PiiIntegrityError() from None
        return json.loads(
            self._open(
                record.body_enc,
                key,
                "idempotency_records",
                "body_enc",
                record.tenant_id,
                record.id,
            )
        )

    def email_index(self, tenant_id, email):
        self._guard(tenant_id)
        return self.service.blind_index(tenant_id, [email_input(email)])[0]

    def name_indexes(self, tenant_id, tokens):
        self._guard(tenant_id)
        return self.service.blind_index(tenant_id, [name_input(token) for token in tokens])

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

    def add(self, record, *, first_name, last_name, email):
        """All crypto precedes the first candidate flush; no plaintext fallback."""
        self._guard(record.tenant_id)
        generated = self.service.generate_dek(record.tenant_id)
        try:
            self._write_fields(
                record, generated.plaintext, first_name=first_name, last_name=last_name, email=email
            )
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

    def _write_fields(self, record, key, *, first_name, last_name, email):
        fields = dict(first_name=first_name, last_name=last_name, email=email)
        indexes = self.service.blind_index(
            record.tenant_id,
            [
                email_input(email),
                *(name_input(token) for token in name_tokens(first_name, last_name)),
            ],
        )
        for column in ("first_name", "last_name", "email"):
            setattr(
                record,
                column + "_enc",
                self._seal(
                    fields[column],
                    key,
                    "candidate_cases",
                    column + "_enc",
                    record.tenant_id,
                    record.id,
                ),
            )
        record.email_bidx, record.name_tokens_bidx = indexes[0], indexes[1:]

    def backfill(self, record):
        self._write_fields(
            record,
            self._key(record, create=True),
            first_name=record.first_name,
            last_name=record.last_name,
            email=record.email,
        )

    def consent(self, consent, *, text):
        record = self.lock_case(consent.tenant_id, consent.candidate_case_id)
        if record is None or record.anonymized_at is not None:
            raise KeyDestroyed() from None
        if text is not None:
            consent.text_enc = self._seal(
                text,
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
