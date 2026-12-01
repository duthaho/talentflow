"""Generate the landing demo's rules from the real generic stage command.

Runs ``TransitionCandidateHandler.handle`` with in-memory ports over every
(from, to, approved_offer) case and writes ``rules.json`` (the contract the
demo engine reads) and ``rules.golden.json`` (the outcome matrix the engine
must reproduce). ``tests/unit/test_landing_demo_rules.py`` fails when the
committed files differ from a fresh run. Regenerate with ``make landing-rules``.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import yaml

from app.modules.candidates.application.transition_candidate import (
    ApprovedOfferRequiredError,
    OfferStageManagedByOfferFlowError,
    TransitionCandidateCommand,
    TransitionCandidateHandler,
)
from app.modules.candidates.domain.candidate_case import CandidateCase
from app.modules.workflow.domain.candidate_state_machine import (
    _ALLOWED_TRANSITIONS,
    CandidateStage,
    InvalidTransitionError,
)

ROOT = Path(__file__).resolve().parents[1]
DEMO_DIR = ROOT / "apps/landing/src/demo"
ASYNCAPI = ROOT / "docs/events/asyncapi.yaml"
SOURCES = (
    "app/modules/candidates/application/transition_candidate.py",
    "app/modules/candidates/domain/candidate_case.py",
    "app/modules/candidates/domain/start_date.py",
    "app/modules/workflow/domain/candidate_state_machine.py",
    "docs/events/asyncapi.yaml",
)
STAGE_CHANGED_MESSAGE = "CandidateCaseStageChangedV1"
RULES = (
    (OfferStageManagedByOfferFlowError, "offer_flow"),
    (ApprovedOfferRequiredError, "approved_offer_required"),
    (InvalidTransitionError, "invalid_transition"),
)


class _Repository:
    def __init__(self, candidate: CandidateCase):
        self.candidate = candidate

    def get(self, *, candidate_id: str, tenant_id: str) -> CandidateCase | None:
        return self.candidate

    def transition(self, *, candidate: CandidateCase, expected_version: int) -> bool:
        self.candidate = candidate
        return True


class _ApprovedOffers:
    def __init__(self, approved: bool):
        self.approved = approved

    def has_approved_offer(self, *, candidate_id: str, tenant_id: str) -> bool:
        return self.approved


class _Audit:
    def __init__(self) -> None:
        self.entries: list[dict[str, object]] = []

    def candidate_stage_transitioned(
        self, *, candidate: CandidateCase, prior_stage: str, actor_id: str, correlation_id: str
    ) -> None:
        self.entries.append({"from_stage": prior_stage, "to_stage": candidate.stage.value})


class _UnitOfWork:
    committed = False

    def commit(self) -> None:
        self.committed = True


def _rule_for(error: Exception) -> str:
    for kind, rule in RULES:
        if isinstance(error, kind):
            return rule
    raise TypeError(f"Unmapped refusal {type(error).__name__}: {error}")


def run_case(source: CandidateStage, target: CandidateStage, approved_offer: bool) -> dict:
    case = {"from": source.value, "to": target.value, "approved_offer": approved_offer}
    audit, unit_of_work = _Audit(), _UnitOfWork()
    handler = TransitionCandidateHandler(
        repository=_Repository(CandidateCase("case", "tenant", "req", source, 1)),
        approved_offers=_ApprovedOffers(approved_offer),
        audit=audit,
        unit_of_work=unit_of_work,
    )
    command = TransitionCandidateCommand("case", "tenant", target.value, 1, "actor", "corr")
    try:
        result = handler.handle(command)
    except Exception as error:  # noqa: BLE001 - every refusal must map to a known rule
        return {**case, "outcome": "refused", "rule": _rule_for(error), "detail": str(error)}
    if not unit_of_work.committed or len(audit.entries) != 1:
        raise AssertionError(f"Accepted move without audit and commit: {case}")
    return {**case, "outcome": "accepted", "version": result.version}


def golden() -> list[dict]:
    return [
        run_case(source, target, approved)
        for source in CandidateStage
        for target in CandidateStage
        for approved in (False, True)
    ]


def _template(cases: list[dict], rule: str) -> str:
    refused = [c for c in cases if c.get("rule") == rule]
    candidates = {
        c["detail"].replace(c["from"], "{from}").replace(c["to"], "{to}")
        for c in refused
        if c["from"] not in c["to"] and c["to"] not in c["from"]
    }
    if len(candidates) != 1:
        raise AssertionError(f"Rule {rule} has no single message template: {sorted(candidates)}")
    template = candidates.pop()
    for case in refused:
        if template.replace("{from}", case["from"]).replace("{to}", case["to"]) != case["detail"]:
            raise AssertionError(f"Template {template!r} does not reproduce {case}")
    return template


def source_digest() -> str:
    digest = hashlib.sha256()
    for name in SOURCES:
        digest.update(name.encode())
        digest.update(b"\0")
        digest.update((ROOT / name).read_bytes())
    return digest.hexdigest()


def rules(cases: list[dict]) -> dict:
    spec = yaml.safe_load(ASYNCAPI.read_text(encoding="utf-8"))
    schemas = spec["components"]["schemas"]
    payload = spec["components"]["messages"][STAGE_CHANGED_MESSAGE]["payload"]["allOf"][1]
    offer_flow = sorted(
        {c["to"] for c in cases if c.get("rule") == "offer_flow"},
        key=lambda s: list(CandidateStage).index(CandidateStage(s)),
    )
    return {
        "source_digest": source_digest(),
        "stages": [stage.value for stage in CandidateStage],
        "allowed_transitions": {
            stage.value: [t.value for t in CandidateStage if t in _ALLOWED_TRANSITIONS[stage]]
            for stage in CandidateStage
        },
        "offer_flow_stages": offer_flow,
        "messages": {rule: _template(cases, rule) for _, rule in RULES},
        "stage_changed_fields": schemas["CandidateCaseStageChangedData"]["required"],
        "event": {
            "type": payload["properties"]["type"]["const"],
            "source": payload["properties"]["source"]["const"],
            "envelope_required": schemas["Envelope"]["required"],
        },
    }


def _dump(value: object) -> str:
    return json.dumps(value, indent=2) + "\n"


def render() -> dict[str, str]:
    cases = golden()
    return {
        "rules.json": _dump(rules(cases)),
        "rules.golden.json": _dump({"source_digest": source_digest(), "cases": cases}),
    }


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEMO_DIR
    target.mkdir(parents=True, exist_ok=True)
    for name, text in render().items():
        (target / name).write_text(text, encoding="utf-8")
        print(f"Wrote {target / name}")
