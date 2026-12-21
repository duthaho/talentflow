from datetime import UTC, datetime

from sqlalchemy import LargeBinary, bindparam, func, select, update
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.audit.persistence import append_audit
from app.modules.candidates.application.create_candidate import CandidateEmailAlreadyExistsError
from app.modules.candidates.application.ports import (
    CandidateDetail,
    CandidateListItem,
    CandidatePage,
)
from app.modules.candidates.domain.candidate_case import CandidateCase
from app.modules.candidates.domain.pii_terms import EmailQuery, parse_candidate_query
from app.modules.candidates.infrastructure.pii_vault import (
    CandidatePiiVault,
    commit_candidate,
    mark_subject,
)
from app.modules.candidates.persistence import CandidateCase as CandidateCaseRecord
from app.modules.candidates.persistence import CandidateConsent
from app.modules.organization.persistence import Requisition
from app.modules.workflow.domain.candidate_state_machine import CandidateStage
from app.shared.events import record_event


class SqlAlchemyCandidateRepository:
    def __init__(self, session: Session):
        self._session = session

    def get_many(self, tenant_id: str, ids: list[str]) -> list[dict]:
        rows = self._session.execute(
            select(CandidateCaseRecord, Requisition)
            .join(Requisition, Requisition.id == CandidateCaseRecord.requisition_id)
            .where(
                CandidateCaseRecord.tenant_id == tenant_id,
                Requisition.tenant_id == tenant_id,
                CandidateCaseRecord.id.in_(ids),
                CandidateCaseRecord.anonymized_at.is_(None),
            )
        ).all()
        opened = CandidatePiiVault(self._session).open_cases(tenant_id, [row[0] for row in rows])
        items = {
            record.id: dict(
                id=record.id,
                **opened[record.id],
                stage=record.stage,
                source=record.source,
                created_at=record.created_at,
                requisition=dict(id=req.id, title=req.title, department=req.department),
            )
            for record, req in rows
        }
        return [items[case_id] for case_id in ids if case_id in items]

    def get_detail(self, *, candidate_id: str, tenant_id: str) -> CandidateDetail | None:
        record = self._session.scalar(
            select(CandidateCaseRecord).where(
                CandidateCaseRecord.id == candidate_id, CandidateCaseRecord.tenant_id == tenant_id
            )
        )
        if record is None:
            return None
        vault = CandidatePiiVault(self._session)
        pii = vault.open_cases(tenant_id, [record])[record.id]
        consent = self._session.get(CandidateConsent, record.id)
        created_at = record.created_at
        return CandidateDetail(
            hire_start_date=record.hire_start_date,
            source=record.source,
            consent={
                "version": consent.version,
                "text": vault.open_consent(record, consent),
                "accepted_at": consent.accepted_at,
            }
            if consent
            else None,
            id=record.id,
            requisition_id=record.requisition_id,
            **pii,
            stage=record.stage,
            version=record.version,
            created_at=created_at.replace(tzinfo=UTC) if created_at.tzinfo is None else created_at,
        )

    def get(self, *, candidate_id: str, tenant_id: str) -> CandidateCase | None:
        record = self._session.scalar(
            select(CandidateCaseRecord).where(
                CandidateCaseRecord.id == candidate_id, CandidateCaseRecord.tenant_id == tenant_id
            )
        )
        return self._to_domain(record) if record is not None else None

    def email_exists(self, *, tenant_id: str, email: str) -> bool:
        return (
            self._session.scalar(
                select(CandidateCaseRecord.id).where(
                    CandidateCaseRecord.tenant_id == tenant_id,
                    CandidateCaseRecord.email_bidx
                    == CandidatePiiVault(self._session).email_index(tenant_id, email),
                )
            )
            is not None
        )

    def add(
        self,
        *,
        candidate: CandidateCase,
        first_name: str,
        last_name: str,
        email: str,
        created_by: str,
    ) -> None:
        try:
            CandidatePiiVault(self._session).add(
                CandidateCaseRecord(
                    id=candidate.id,
                    tenant_id=candidate.tenant_id,
                    requisition_id=candidate.requisition_id,
                    stage=candidate.stage.value,
                    version=candidate.version,
                    created_by=created_by,
                ),
                first_name=first_name,
                last_name=last_name,
                email=email,
            )
        except IntegrityError as error:
            constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
            if (
                constraint == "uq_candidate_case_tenant_email_bidx"
                or "candidate_cases.tenant_id, candidate_cases.email_bidx" in str(error.orig)
            ):
                raise CandidateEmailAlreadyExistsError(
                    "Candidate email already exists in this tenant"
                ) from None
            raise

        mark_subject(self._session, candidate.tenant_id, candidate.id)
        record_event(
            self._session,
            topic="candidate_case.created.v1",
            tenant_id=candidate.tenant_id,
            subject=candidate.id,
            actor_id=created_by,
            data={
                "candidate_case_id": candidate.id,
                "requisition_id": candidate.requisition_id,
                "stage": candidate.stage.value,
                "channel": "recruiter",
                "version": candidate.version,
            },
        )

    def transition(self, *, candidate: CandidateCase, expected_version: int) -> bool:
        prior = self.get(candidate_id=candidate.id, tenant_id=candidate.tenant_id)
        result = self._session.execute(
            update(CandidateCaseRecord)
            .where(
                CandidateCaseRecord.id == candidate.id,
                CandidateCaseRecord.tenant_id == candidate.tenant_id,
                CandidateCaseRecord.version == expected_version,
            )
            .values(
                stage=candidate.stage.value,
                version=candidate.version,
                hire_start_date=candidate.hire_start_date,
                terminal_at=datetime.now(UTC)
                if candidate.stage.value in {"rejected", "withdrawn"}
                else None,
            )
        )
        if result.rowcount == 1:
            mark_subject(self._session, candidate.tenant_id, candidate.id)
            record_event(
                self._session,
                topic="candidate_case.stage_changed.v1",
                tenant_id=candidate.tenant_id,
                subject=candidate.id,
                data={
                    "candidate_case_id": candidate.id,
                    "from_stage": prior.stage.value,
                    "to_stage": candidate.stage.value,
                    "version": candidate.version,
                },
            )
        return result.rowcount == 1

    def list_page(
        self,
        *,
        tenant_id: str,
        stage: str | None,
        requisition_id: str | None,
        cursor: str | None,
        limit: int,
        q: str | None = None,
    ) -> CandidatePage:
        filters = [CandidateCaseRecord.tenant_id == tenant_id]
        if stage:
            filters.append(CandidateCaseRecord.stage == stage)
        if requisition_id:
            filters.append(CandidateCaseRecord.requisition_id == requisition_id)
        if q is not None:
            vault = CandidatePiiVault(self._session)
            query = parse_candidate_query(q)
            if isinstance(query, EmailQuery):
                filters.append(
                    CandidateCaseRecord.email_bidx == vault.email_index(tenant_id, query.email)
                )
            else:
                indexes = vault.name_indexes(tenant_id, query.tokens)
                if self._session.get_bind().dialect.name == "postgresql":
                    filters.append(
                        CandidateCaseRecord.name_tokens_bidx.op("@>")(
                            bindparam("name_indexes", indexes, type_=ARRAY(LargeBinary))
                        )
                    )
                else:
                    for index in indexes:
                        values = func.json_each(CandidateCaseRecord.name_tokens_bidx).table_valued(
                            "value"
                        )
                        filters.append(
                            select(values.c.value).where(values.c.value == index.hex()).exists()
                        )
        cursor_filters = [*filters, CandidateCaseRecord.id > cursor] if cursor else filters
        records = self._session.scalars(
            select(CandidateCaseRecord)
            .where(*cursor_filters)
            .order_by(CandidateCaseRecord.id)
            .limit(limit + 1)
        ).all()
        page = records[:limit]
        total = (
            self._session.scalar(
                select(func.count()).select_from(CandidateCaseRecord).where(*filters)
            )
            or 0
        )
        opened = CandidatePiiVault(self._session).open_cases(tenant_id, page)
        return CandidatePage(
            items=[
                CandidateListItem(
                    id=record.id,
                    requisition_id=record.requisition_id,
                    **opened[record.id],
                    stage=record.stage,
                    version=record.version,
                )
                for record in page
            ],
            next_cursor=page[-1].id if len(records) > limit else None,
            total=total,
        )

    @staticmethod
    def _to_domain(record: CandidateCaseRecord) -> CandidateCase:
        return CandidateCase(
            id=record.id,
            tenant_id=record.tenant_id,
            requisition_id=record.requisition_id,
            stage=CandidateStage(record.stage),
            version=record.version,
            hire_start_date=record.hire_start_date,
        )


class SqlAlchemyRequisitionRepository:
    def __init__(self, session: Session):
        self._session = session

    def exists(self, *, requisition_id: str, tenant_id: str) -> bool:
        return (
            self._session.scalar(
                select(Requisition.id).where(
                    Requisition.id == requisition_id, Requisition.tenant_id == tenant_id
                )
            )
            is not None
        )


class SqlAlchemyAuditRecorder:
    def __init__(self, session: Session):
        self._session = session

    def candidate_created(
        self, *, candidate: CandidateCase, actor_id: str, correlation_id: str
    ) -> None:
        append_audit(
            self._session,
            tenant_id=candidate.tenant_id,
            actor_id=actor_id,
            action="candidate_case.created",
            aggregate_type="candidate_case",
            aggregate_id=candidate.id,
            correlation_id=correlation_id,
            metadata_json={
                "requisition_id": candidate.requisition_id,
                "stage": candidate.stage.value,
            },
        )

    def candidate_stage_transitioned(
        self,
        *,
        candidate: CandidateCase,
        prior_stage: str,
        actor_id: str,
        correlation_id: str,
    ) -> None:
        append_audit(
            self._session,
            tenant_id=candidate.tenant_id,
            actor_id=actor_id,
            action="candidate_case.stage_transitioned",
            aggregate_type="candidate_case",
            aggregate_id=candidate.id,
            correlation_id=correlation_id,
            metadata_json={
                "from_stage": prior_stage,
                "to_stage": candidate.stage.value,
                "version": candidate.version,
            },
        )


class SqlAlchemyUnitOfWork:
    def __init__(self, session: Session):
        self._session = session

    def commit(self) -> None:
        commit_candidate(self._session)
