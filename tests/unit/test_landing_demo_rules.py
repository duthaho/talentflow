import json

import pytest

from app.modules.workflow.domain import candidate_state_machine
from app.modules.workflow.domain.candidate_state_machine import CandidateStage
from scripts import landing_demo_rules
from scripts.landing_demo_rules import DEMO_DIR, render, run_case


def test_committed_rules_match_a_fresh_generation():
    for name, text in render().items():
        committed = (DEMO_DIR / name).read_text(encoding="utf-8")
        assert committed == text, f"{name} is stale; run `make landing-rules`"


def test_golden_covers_every_case_once():
    cases = json.loads(render()["rules.golden.json"])["cases"]

    assert len(cases) == 162
    assert len({(c["from"], c["to"], c["approved_offer"]) for c in cases}) == 162


@pytest.mark.parametrize(
    ("source", "target", "approved", "rule"),
    [
        ("applied", "hired", False, "invalid_transition"),
        ("hired", "withdrawn", False, "invalid_transition"),
        ("hired", "offer_approved", True, "offer_flow"),
        ("interviewing", "offer_pending_approval", True, "offer_flow"),
        ("offer_pending_approval", "offer_approved", True, "offer_flow"),
        ("offer_approved", "hired", False, "approved_offer_required"),
    ],
)
def test_refusals_follow_the_api_guard_order(source, target, approved, rule):
    case = run_case(CandidateStage(source), CandidateStage(target), approved)

    assert case["outcome"] == "refused"
    assert case["rule"] == rule


def test_hiring_with_an_approved_offer_is_accepted_and_bumps_the_version():
    case = run_case(CandidateStage.OFFER_APPROVED, CandidateStage.HIRED, True)

    assert case == {
        "from": "offer_approved",
        "to": "hired",
        "approved_offer": True,
        "outcome": "accepted",
        "version": 2,
    }


def test_a_backend_rule_change_makes_the_committed_files_stale(monkeypatch):
    table = dict(candidate_state_machine._ALLOWED_TRANSITIONS)
    table[CandidateStage.APPLIED] = table[CandidateStage.APPLIED] | {CandidateStage.HIRED}
    monkeypatch.setattr(candidate_state_machine, "_ALLOWED_TRANSITIONS", table)
    monkeypatch.setattr(landing_demo_rules, "_ALLOWED_TRANSITIONS", table)

    golden = render()["rules.golden.json"]

    assert golden != (DEMO_DIR / "rules.golden.json").read_text(encoding="utf-8")


def test_an_unknown_refusal_fails_loudly():
    with pytest.raises(TypeError, match="Unmapped refusal"):
        landing_demo_rules._rule_for(RuntimeError("new guard"))


def test_rules_carry_the_event_contract_from_asyncapi():
    rules = json.loads(render()["rules.json"])

    assert rules["event"]["type"] == "candidate_case.stage_changed.v1"
    assert rules["event"]["envelope_required"][:4] == ["specversion", "id", "source", "type"]
    assert rules["stage_changed_fields"] == [
        "candidate_case_id",
        "from_stage",
        "to_stage",
        "version",
    ]
