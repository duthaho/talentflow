"""Tenant-bound blind-index reads; never decrypt an entire tenant to search it."""

from sqlalchemy import LargeBinary, bindparam, func, select
from sqlalchemy.dialects.postgresql import ARRAY

from app.modules.candidates.infrastructure.models import CandidateCase
from app.modules.candidates.infrastructure.pii_vault import CandidatePiiVault


class CandidateNameLookup:
    def __init__(self, session):
        self.session = session

    def ids_for_words(self, tenant_id, words, cap=1000):
        vault = CandidatePiiVault(self.session)
        result, truncated = {}, False
        for word in words:
            index = vault.name_indexes(tenant_id, (word,))[0]
            if self.session.get_bind().dialect.name == "postgresql":
                match = CandidateCase.name_tokens_bidx.op("@>")(
                    bindparam("name_indexes", [index], type_=ARRAY(LargeBinary))
                )
            else:
                values = func.json_each(CandidateCase.name_tokens_bidx).table_valued("value")
                match = select(values.c.value).where(values.c.value == index.hex()).exists()
            ids = self.session.scalars(
                select(CandidateCase.id)
                .where(
                    CandidateCase.tenant_id == tenant_id,
                    CandidateCase.anonymized_at.is_(None),
                    match,
                )
                .order_by(CandidateCase.id)
                .limit(cap + 1)
            ).all()
            truncated |= len(ids) > cap
            result[word] = frozenset(ids[:cap])
        return result, truncated

    def ids_for_email(self, tenant_id, email):
        return frozenset(
            self.session.scalars(
                select(CandidateCase.id)
                .where(
                    CandidateCase.tenant_id == tenant_id,
                    CandidateCase.anonymized_at.is_(None),
                    CandidateCase.email_bidx
                    == CandidatePiiVault(self.session).email_index(tenant_id, email),
                )
                .limit(1)
            )
        )
