// Prototype-only, hand-mirrored copy of the generic stage command rules. Stage 2 replaces it
// with the generated rules.json and its drift guard (spec DUTH-164, AC14).
(function () {
  "use strict";

  var STAGES = [
    "applied",
    "screening",
    "interviewing",
    "offer_pending_approval",
    "offer_approved",
    "offer_rejected",
    "hired",
    "rejected",
    "withdrawn",
  ];

  var LABELS = {
    applied: "Applied",
    screening: "Screening",
    interviewing: "Interviewing",
    offer_pending_approval: "Offer pending",
    offer_approved: "Offer approved",
    offer_rejected: "Offer rejected",
    hired: "Hired",
    rejected: "Rejected",
    withdrawn: "Withdrawn",
  };

  var ALLOWED = {
    applied: ["screening", "rejected", "withdrawn"],
    screening: ["interviewing", "rejected", "withdrawn"],
    interviewing: ["offer_pending_approval", "rejected", "withdrawn"],
    offer_pending_approval: ["offer_approved", "offer_rejected", "withdrawn"],
    offer_approved: ["hired", "withdrawn"],
    offer_rejected: ["rejected", "withdrawn"],
    hired: [],
    rejected: [],
    withdrawn: [],
  };

  var OFFER_FLOW = ["offer_pending_approval", "offer_approved", "offer_rejected"];

  var MESSAGES = {
    offer_flow: "Offer stages can only be changed through the offers flow",
    approved_offer_required: "An approved offer is required before hiring a candidate",
    invalid_transition: "Invalid candidate stage transition: {from} -> {to}",
  };

  var TENANT_ID = "7f3c1a20-5b6e-4d0a-9c11-2e8f00a1b001";
  var REQUISITION = { id: "REQ-0142", title: "Senior Platform Engineer" };

  var SEED = [
    { id: "c0a8f1e2-0001-4f6b-8a10-000000000001", name: "Mai Linh Tran", stage: "applied", approved_offer: false },
    { id: "c0a8f1e2-0002-4f6b-8a10-000000000002", name: "Sam Kowalski", stage: "applied", approved_offer: false },
    { id: "c0a8f1e2-0003-4f6b-8a10-000000000003", name: "Jonas Weber", stage: "screening", approved_offer: false },
    { id: "c0a8f1e2-0004-4f6b-8a10-000000000004", name: "Amara Okafor", stage: "interviewing", approved_offer: false },
    { id: "c0a8f1e2-0005-4f6b-8a10-000000000005", name: "Diego Alvarez", stage: "offer_pending_approval", approved_offer: false },
    { id: "c0a8f1e2-0006-4f6b-8a10-000000000006", name: "Priya Raman", stage: "offer_approved", approved_offer: true },
  ];

  function clone(list) {
    return list.map(function (c) {
      return { id: c.id, name: c.name, stage: c.stage, approved_offer: c.approved_offer, version: 1 };
    });
  }

  var counter = 0;
  function fakeUuid(prefix) {
    counter += 1;
    var hex = (counter + 0x1000).toString(16);
    return prefix + "-7c2e-4a51-b0d3-" + ("000000000000" + hex).slice(-12);
  }

  function refusal(rule, from, to) {
    var text = MESSAGES[rule].replace("{from}", from).replace("{to}", to);
    return { ok: false, status: 422, rule: rule, detail: text };
  }

  // Guard order follows TransitionCandidate.handle: offer-flow target, approved offer, state machine.
  function check(candidate, to) {
    if (OFFER_FLOW.indexOf(to) !== -1) return refusal("offer_flow", candidate.stage, to);
    if (candidate.stage === "offer_approved" && to === "hired" && !candidate.approved_offer) {
      return refusal("approved_offer_required", candidate.stage, to);
    }
    if (ALLOWED[candidate.stage].indexOf(to) === -1) {
      return refusal("invalid_transition", candidate.stage, to);
    }
    return { ok: true };
  }

  function createDemo() {
    var state = { candidates: clone(SEED), log: [] };
    var clock = Date.parse("2026-11-30T09:00:00Z");

    function find(id) {
      for (var i = 0; i < state.candidates.length; i += 1) {
        if (state.candidates[i].id === id) return state.candidates[i];
      }
      return null;
    }

    function move(id, to) {
      var candidate = find(id);
      var verdict = check(candidate, to);
      if (!verdict.ok) return verdict;
      var from = candidate.stage;
      candidate.stage = to;
      candidate.version += 1;
      clock += 47000;
      var time = new Date(clock).toISOString();
      var correlation = fakeUuid("9d41b6f0");
      var audit = {
        action: "candidate_case.stage_transitioned",
        entity_id: candidate.id,
        actor_id: "user:recruiter.demo",
        before: { stage: from },
        after: { stage: to, version: candidate.version },
        correlation_id: correlation,
        occurred_at: time,
      };
      var envelope = {
        specversion: "1.0",
        id: fakeUuid("e5b70c19"),
        source: "urn:talentflow:candidates",
        type: "candidate_case.stage_changed.v1",
        time: time,
        datacontenttype: "application/json",
        subject: candidate.id,
        tenantid: TENANT_ID,
        correlationid: correlation,
        causationid: correlation,
        actorid: "user:recruiter.demo",
        data: {
          candidate_case_id: candidate.id,
          from_stage: from,
          to_stage: to,
          version: candidate.version,
        },
      };
      var entry = { candidate: candidate, from: from, to: to, version: candidate.version, audit: audit, envelope: envelope };
      state.log.unshift(entry);
      return { ok: true, entry: entry };
    }

    function reset() {
      state.candidates = clone(SEED);
      state.log = [];
      clock = Date.parse("2026-11-30T09:00:00Z");
      counter = 0;
    }

    return {
      candidates: function () { return state.candidates; },
      log: function () { return state.log; },
      find: find,
      check: function (id, to) { return check(find(id), to); },
      move: move,
      reset: reset,
    };
  }

  window.TalentFlowDemo = {
    STAGES: STAGES,
    LABELS: LABELS,
    ALLOWED: ALLOWED,
    OFFER_FLOW: OFFER_FLOW,
    REQUISITION: REQUISITION,
    createDemo: createDemo,
  };
})();
