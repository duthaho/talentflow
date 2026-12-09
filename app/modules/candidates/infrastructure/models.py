from datetime import UTC, date, datetime
from uuid import uuid4

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.modules.candidates.infrastructure.pii_types import BlindIndexes
from app.shared.database import Base


def now_utc() -> datetime:
    return datetime.now(UTC)


class CandidateCase(Base):
    __tablename__ = "candidate_cases"
    __table_args__ = (
        UniqueConstraint("tenant_id", "email", name="uq_candidate_case_tenant_email"),
        UniqueConstraint("id", "tenant_id", name="uq_candidate_case_id_tenant"),
        UniqueConstraint("tenant_id", "email_bidx", name="uq_candidate_case_tenant_email_bidx"),
        Index("ix_candidate_cases_name_tokens_bidx", "name_tokens_bidx", postgresql_using="gin"),
        CheckConstraint("source IN ('staff', 'careers')", name="ck_candidate_cases_source"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    tenant_id: Mapped[str] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    requisition_id: Mapped[str] = mapped_column(
        ForeignKey("requisitions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    first_name: Mapped[str] = mapped_column(String(100), nullable=True)
    last_name: Mapped[str] = mapped_column(String(100), nullable=True)
    email: Mapped[str] = mapped_column(String(320), nullable=True)
    first_name_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    last_name_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    email_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    email_bidx: Mapped[bytes | None] = mapped_column(LargeBinary)
    name_tokens_bidx: Mapped[list[bytes] | None] = mapped_column(BlindIndexes)
    source: Mapped[str] = mapped_column(String(20), nullable=False, server_default="staff")
    stage: Mapped[str] = mapped_column(String(40), nullable=False, default="applied")
    version: Mapped[int] = mapped_column(default=1, nullable=False)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now_utc, nullable=False
    )
    hire_start_date: Mapped[date | None] = mapped_column(Date)
    anonymized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    terminal_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )


class CandidateConsent(Base):
    __tablename__ = "candidate_consents"
    candidate_case_id: Mapped[str] = mapped_column(
        ForeignKey("candidate_cases.id", ondelete="CASCADE"), primary_key=True
    )
    tenant_id: Mapped[str] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[str] = mapped_column(String(40), nullable=False)
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    text_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CandidateDataKey(Base):
    __tablename__ = "candidate_data_keys"
    __table_args__ = (
        ForeignKeyConstraint(
            ["candidate_case_id", "tenant_id"],
            ["candidate_cases.id", "candidate_cases.tenant_id"],
            ondelete="CASCADE",
            name="fk_candidate_data_key_case_tenant",
        ),
    )
    candidate_case_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    wrapped_dek: Mapped[str] = mapped_column(Text, nullable=False)
    kek_version: Mapped[int] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now_utc, nullable=False
    )
