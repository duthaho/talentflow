"""Tenant-scoped maintenance; wraps change, encrypted fields and indexes never do."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import exists, func, select, update

from app.modules.audit.persistence import AuditEvent, append_audit
from app.modules.candidates.persistence import CandidateCase, CandidateDataKey
from app.modules.organization.persistence import Tenant
from app.shared.crypto.ports import PiiIntegrityError, wrap_version


class TenantKeysDestroyed(ValueError):
    """A durable destruction request prevents all future key provisioning."""


def audit(session, tenant_id, action, *, operator="pii-operator", **metadata):
    return append_audit(
        session,
        tenant_id=tenant_id,
        actor_id=operator,
        action=action,
        aggregate_type="tenant",
        aggregate_id=tenant_id,
        correlation_id=str(uuid4()),
        metadata_json=metadata,
    )


def lock_tenant(session, tenant_id, *, destroying=False):
    # Serialize operators without blocking FK KEY SHARE locks from audit/creates.
    # FOR UPDATE here could deadlock with a concurrent audit-chain append.
    if (
        session.scalar(
            select(Tenant.id).where(Tenant.id == tenant_id).with_for_update(key_share=True)
        )
        is None
    ):
        raise ValueError("Tenant not found")
    if not destroying and session.scalar(
        select(
            exists().where(
                AuditEvent.tenant_id == tenant_id, AuditEvent.action == "pii.tenant.keys_destroyed"
            )
        )
    ):
        raise TenantKeysDestroyed("Tenant key destruction has been requested")


def rotate(session, service, tenant_id, *, operator="pii-operator"):
    lock_tenant(session, tenant_id)
    service.rotate_kek(tenant_id)
    version = service.kek_versions(tenant_id).latest
    audit(session, tenant_id, "pii.kek.rotated", operator=operator, version=version)
    return version


def remaining(session, tenant_id, version):
    return session.scalar(
        select(func.count())
        .select_from(CandidateDataKey)
        .where(CandidateDataKey.tenant_id == tenant_id, CandidateDataKey.kek_version < version)
    )


def rewrap_batch(session, service, tenant_id, version, *, batch_size=100):
    if version < 1 or batch_size < 1:
        raise ValueError("Version and batch size must be positive")
    # Lock cases in the same order as purge and the vault. Locking only the key
    # would invert purge's case -> key order and permit a deadlock.
    cases = session.scalars(
        select(CandidateCase.id)
        .where(
            CandidateCase.tenant_id == tenant_id,
            CandidateCase.anonymized_at.is_(None),
            exists().where(
                CandidateDataKey.candidate_case_id == CandidateCase.id,
                CandidateDataKey.tenant_id == CandidateCase.tenant_id,
                CandidateDataKey.kek_version < version,
            ),
        )
        .order_by(CandidateCase.id)
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    ).all()
    keys = session.execute(
        select(CandidateDataKey.candidate_case_id, CandidateDataKey.wrapped_dek).where(
            CandidateDataKey.tenant_id == tenant_id,
            CandidateDataKey.candidate_case_id.in_(cases),
            CandidateDataKey.kek_version < version,
        )
    ).all()
    if not keys:
        return 0
    wrapped = service.rewrap(tenant_id, [key.wrapped_dek for key in keys])
    if len(wrapped) != len(keys):
        raise PiiIntegrityError() from None
    count = 0
    for key, (value, reported_version) in zip(keys, wrapped, strict=True):
        actual = wrap_version(value)
        if actual != reported_version or actual < version:
            raise PiiIntegrityError() from None
        count += session.execute(
            update(CandidateDataKey)
            .where(
                CandidateDataKey.candidate_case_id == key.candidate_case_id,
                CandidateDataKey.tenant_id == tenant_id,
                CandidateDataKey.wrapped_dek == key.wrapped_dek,
            )
            .values(wrapped_dek=value, kek_version=actual)
        ).rowcount
    return count


def finalize(session, service, tenant_id, *, grace_seconds, now=None, operator="pii-operator"):
    lock_tenant(session, tenant_id)
    version = service.kek_versions(tenant_id).latest
    rotation = session.scalar(
        select(AuditEvent)
        .where(AuditEvent.tenant_id == tenant_id, AuditEvent.action == "pii.kek.rotated")
        .order_by(AuditEvent.seq.desc())
        .limit(1)
    )
    if rotation is None or rotation.metadata_json.get("version") != version:
        raise ValueError("No matching rotation checkpoint; rotate through pii_keys first")
    rotated_at = rotation.created_at
    if rotated_at.tzinfo is None:
        rotated_at = rotated_at.replace(tzinfo=UTC)
    if ((now or datetime.now(UTC)) - rotated_at).total_seconds() < grace_seconds:
        raise ValueError("Rotation grace period has not elapsed")
    missing = session.scalar(
        select(
            exists().where(
                CandidateCase.tenant_id == tenant_id,
                CandidateCase.anonymized_at.is_(None),
                ~exists().where(
                    CandidateDataKey.tenant_id == tenant_id,
                    CandidateDataKey.candidate_case_id == CandidateCase.id,
                ),
            )
        )
    )
    if remaining(session, tenant_id, version) or missing:
        raise ValueError("Rewrap incomplete; rerun pii_rewrap and verify backfill")
    service.retire_kek_versions(tenant_id, version)
    audit(session, tenant_id, "pii.kek.min_decryption_raised", operator=operator, version=version)
    return version


def destroy(session, service, tenant_id, *, operator="pii-operator"):
    lock_tenant(session, tenant_id, destroying=True)
    audit(session, tenant_id, "pii.tenant.keys_destroyed", operator=operator)
    # Intent must survive even if deletion only partially succeeds. The event is
    # explicitly a destruction request; successful CLI exit proves both 404s.
    session.commit()
    service.destroy_tenant_keys(tenant_id)
