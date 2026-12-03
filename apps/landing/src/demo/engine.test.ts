import { describe, expect, it } from "vitest";

import golden from "./rules.golden.json";
import rules from "./rules.json";
import { check, initialState, move, SEED, type Stage } from "./engine";

const byName = (name: string) => SEED.find((c) => c.name === name)!;

describe("demo engine against the generated golden matrix (AC14)", () => {
  it("is generated from the same backend sources as rules.json", () => {
    expect(golden.source_digest).toBe(rules.source_digest);
    expect(golden.cases).toHaveLength(162);
  });

  it.each(golden.cases)("$from -> $to (approved offer: $approved_offer) is $outcome", (c) => {
    const state = {
      ...initialState(),
      candidates: [{ id: "x", name: "X", stage: c.from as Stage, approvedOffer: c.approved_offer, version: 1 }],
    };
    const { result } = move(state, "x", c.to as Stage);
    if (c.outcome === "accepted") {
      expect(result.ok).toBe(true);
      if (result.ok) expect(result.move.candidate.version).toBe(c.version);
    } else {
      expect(result).toEqual({ ok: false, status: 422, rule: c.rule, detail: c.detail });
    }
  });
});

describe("refused moves (AC11, AC11a)", () => {
  it.each([
    ["applied", "hired", "Invalid candidate stage transition: applied -> hired"],
    ["hired", "withdrawn", "Invalid candidate stage transition: hired -> withdrawn"],
    ["hired", "offer_approved", "Offer stages can only be changed through the offers flow"],
    ["interviewing", "offer_pending_approval", "Offer stages can only be changed through the offers flow"],
    ["offer_pending_approval", "offer_approved", "Offer stages can only be changed through the offers flow"],
  ] as const)("%s -> %s", (from, to, detail) => {
    expect(check(from, to, true)).toMatchObject({ ok: false, detail });
  });

  it("refuses a hire without an approved offer", () => {
    expect(check("offer_approved", "hired", false)).toMatchObject({
      ok: false,
      rule: "approved_offer_required",
      detail: "An approved offer is required before hiring a candidate",
    });
  });

  it("accepts the seeded approved-offer hire and leaves state untouched on refusal", () => {
    const start = initialState();
    const priya = byName("Priya Raman");
    expect(priya.approvedOffer).toBe(true);
    expect(move(start, priya.id, "hired").result.ok).toBe(true);

    const sam = byName("Sam Kowalski");
    const refused = move(start, sam.id, "hired");
    expect(refused.state).toBe(start);
  });
});

describe("accepted moves (AC10)", () => {
  it("bumps the version and writes an audit entry and a full envelope", () => {
    const sam = byName("Sam Kowalski");
    const { state, result } = move(initialState(), sam.id, "screening");
    if (!result.ok) throw new Error("expected the move to be accepted");

    expect(result.move.previousVersion).toBe(1);
    expect(state.candidates.find((c) => c.id === sam.id)).toMatchObject({ stage: "screening", version: 2 });
    expect(result.move.audit).toMatchObject({
      action: "candidate_case.stage_transitioned",
      metadata: { from_stage: "applied", to_stage: "screening", version: 2 },
    });
    for (const field of rules.event.envelope_required) expect(result.move.envelope).toHaveProperty(field);
    expect(Object.keys(result.move.envelope.data).sort()).toEqual([...rules.stage_changed_fields].sort());
    expect(result.move.envelope).toMatchObject({
      type: "candidate_case.stage_changed.v1",
      subject: sam.id,
      data: { candidate_case_id: sam.id, from_stage: "applied", to_stage: "screening", version: 2 },
    });
  });

  it("reset gives back the seed, not the mutated state", () => {
    const sam = byName("Sam Kowalski");
    move(initialState(), sam.id, "screening");
    expect(initialState().candidates.find((c) => c.id === sam.id)?.stage).toBe("applied");
  });
});
