import { describe, expect, it } from "vitest";

import { facetLabel, facetOptions, toQuery, toggleFilter, validateTerm } from "./search";

describe("validateTerm", () => {
  it("trims and accepts 2 to 100 characters of up to 10 words", () => {
    expect(validateTerm("  backend engineer ")).toEqual({ ok: true, term: "backend engineer" });
    expect(validateTerm("ha.nguyen@example.com")).toEqual({ ok: true, term: "ha.nguyen@example.com" });
  });

  it.each([
    [" a ", "at least 2"],
    ["x".repeat(101), "at most 100"],
    ["one two three four five six seven eight nine ten eleven", "at most 10 words"],
    ["back\u0007end", "control characters"],
  ])("rejects %j", (raw, message) => {
    const result = validateTerm(raw);
    expect(result.ok).toBe(false);
    expect(!result.ok && result.error).toContain(message);
  });
});

describe("toQuery", () => {
  it("sends the term, the page size, only non-empty facets and the cursor", () => {
    expect(toQuery("nguyen", { stage: ["screening", "interviewing"], requisition: ["r-1"], source: [] }, "c-2")).toEqual({
      q: "nguyen",
      limit: 25,
      stage: ["screening", "interviewing"],
      requisition_id: ["r-1"],
      cursor: "c-2",
    });
    expect(toQuery("nguyen", {}, null)).toEqual({ q: "nguyen", limit: 25 });
  });
});

describe("filters", () => {
  it("toggles a value and drops a facet once it is empty", () => {
    const one = toggleFilter({}, "stage", "applied");
    expect(one).toEqual({ stage: ["applied"] });
    expect(toggleFilter(one, "stage", "hired")).toEqual({ stage: ["applied", "hired"] });
    expect(toggleFilter(one, "stage", "applied")).toEqual({});
  });

  it("keeps a selected value the response no longer counts", () => {
    expect(facetOptions([{ value: "applied", count: 3 }], ["applied", "hired"])).toEqual([
      { value: "applied", count: 3 },
      { value: "hired", count: 0 },
    ]);
    expect(facetOptions(undefined)).toEqual([]);
  });

  it("labels values per facet and falls back to the raw value", () => {
    expect(facetLabel("stage", { value: "offer_pending_approval" })).toBe("Offer pending");
    expect(facetLabel("requisition", { value: "r-1", label: "Backend Engineer" })).toBe("Backend Engineer");
    expect(facetLabel("requisition", { value: "r-1", label: null })).toBe("r-1");
    expect(facetLabel("source", { value: "careers" })).toBe("Careers page");
    expect(facetLabel("offer_status", { value: "none" })).toBe("No offer");
    expect(facetLabel("recommendation", { value: "strong_hire" })).toBe("Strong hire");
    expect(facetLabel("stage", { value: "future_stage" })).toBe("future_stage");
  });
});
