from datetime import UTC, datetime

from app.modules.search.application.ports import CandidateIndexAdmin, CandidateStateReader


class RebuildCandidates:
    """Caller holds search-rebuild advisory lock; the live projector continues."""

    def __init__(
        self,
        reader: CandidateStateReader,
        index: CandidateIndexAdmin,
        barrier=lambda _, document=None: None,
    ):
        self.reader, self.index, self.barrier = reader, index, barrier

    def run(self) -> str:
        self.index.cleanup()
        target = self.index.create()
        self.index.add_sync(target)
        for tenant_id in self.reader.tenant_ids():
            with self.reader.snapshot(tenant_id) as state:
                for case_id in state.case_ids():
                    document = state.document(case_id, datetime.now(UTC))
                    self.barrier("bulk_read", document)
                    if document:
                        self.index.write(target, document, create=True)
                    self.barrier("bulk_write", document)
        # Refresh first so the scan sees create-only writes made with refresh disabled.
        self.index.refresh(target)
        for tenant_id in self.reader.tenant_ids():
            indexed = set(self.index.ids(target, tenant_id))
            with self.reader.snapshot(tenant_id) as state:
                current = set(state.case_ids())
            for case_id in indexed - current:
                self.index.delete(target, tenant_id, case_id)
        self.index.refresh(target)
        self.barrier("pre_swap")
        self.index.swap(target)
        return target
