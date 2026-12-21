// @vitest-environment jsdom
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createApiClient } from "@/lib/api/client";
import { PROBLEM_TYPE_BASE } from "@/lib/api/problem";
import type { SearchItem, SearchResponse } from "@/lib/search/contract";
import { SearchProvider } from "@/lib/search/search-context";

import { HeaderSearch } from "./header-search";
import { SearchResults } from "./search-results";

const nav = vi.hoisted(() => ({ pathname: "/search", push: vi.fn() }));
vi.mock("next/navigation", () => ({ usePathname: () => nav.pathname, useRouter: () => ({ push: nav.push }) }));

function item(id: string, overrides: Partial<SearchItem> = {}): SearchItem {
  return {
    id,
    first_name: "Ha",
    last_name: `Nguyen ${id}`,
    email: "h***@example.com",
    stage: "interviewing",
    source: "careers",
    requisition: { id: "req-1", title: "Backend Engineer", department: "Platform" },
    offer_status: null,
    created_at: "2026-12-01T00:00:00Z",
    matched_on: ["name", "requisition"],
    ...overrides,
  };
}

function page(overrides: Partial<SearchResponse> = {}): SearchResponse {
  return {
    items: [item("c1")],
    facets: {
      stage: [{ value: "interviewing", count: 1 }, { value: "applied", count: 4 }],
      requisition: [{ value: "req-1", label: "Backend Engineer", count: 1 }],
      source: [{ value: "careers", count: 1 }],
      offer_status: [{ value: "none", count: 1 }],
    },
    next_cursor: null,
    total: 1,
    name_match_truncated: false,
    ...overrides,
  };
}

function problem(status: number, slug: string, detail: string) {
  return Response.json({ type: `${PROBLEM_TYPE_BASE}${slug}`, title: slug, status, detail }, { status, headers: { "content-type": "application/problem+json" } });
}

function setup(respond: (query: URLSearchParams) => Response = () => Response.json(page())) {
  const queries: URLSearchParams[] = [];
  const fetch = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    expect(url.pathname).toBe("/api/tf/v1/candidate-search");
    queries.push(url.searchParams);
    return respond(url.searchParams);
  });
  const api = createApiClient({ baseUrl: "http://web.test/api/tf", fetch: fetch as unknown as typeof globalThis.fetch });
  const user = userEvent.setup();
  render(
    <SearchProvider>
      <HeaderSearch />
      <SearchResults api={api} />
    </SearchProvider>,
  );
  async function search(term: string) {
    const box = screen.getByRole("searchbox", { name: "Search candidates" });
    await user.clear(box);
    await user.type(box, `${term}{Enter}`);
  }
  return { queries, user, search, fetch };
}

const results = () => screen.findByRole("list", { name: "Candidates" });

beforeEach(() => {
  nav.pathname = "/search";
  nav.push.mockReset();
  window.history.replaceState(null, "", "/search");
});

describe("candidate search", () => {
  it("asks for a term before searching and sends nothing", () => {
    setup();
    expect(screen.getByText(/in the box at the top of the page/)).toBeInTheDocument();
  });

  it("validates the term in the browser", async () => {
    const { search, fetch } = setup();
    await search("a");
    expect(screen.getByRole("alert")).toHaveTextContent("Enter at least 2 characters.");
    expect(screen.getByRole("searchbox")).toHaveAttribute("aria-invalid", "true");
    expect(fetch).not.toHaveBeenCalled();
  });

  it("shows results that link to the candidate detail, with the email exactly as the API masked it", async () => {
    const { search, queries } = setup();
    await search("  Nguyen backend ");
    const list = within(await results());
    expect(list.getByRole("link", { name: "Ha Nguyen c1" })).toHaveAttribute("href", "/candidates/c1");
    expect(list.getByText("h***@example.com")).toBeInTheDocument();
    expect(list.getByText("Interviewing")).toBeInTheDocument();
    expect(list.getByText("Matched on Name, Requisition")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Results for “Nguyen backend”" })).toBeInTheDocument();
    expect(screen.getByText("1 candidate")).toBeInTheDocument();
    expect(Object.fromEntries(queries[0])).toEqual({ q: "Nguyen backend", limit: "25" });
  });

  it("never writes the term to the URL or history, and does not navigate when already on the results page", async () => {
    const length = window.history.length;
    const { search } = setup();
    await search("Nguyen");
    await results();
    expect(nav.push).not.toHaveBeenCalled();
    expect(window.location.href).toBe("http://localhost:3000/search");
    expect(window.history.length).toBe(length);
    expect(JSON.stringify(window.history.state)).not.toContain("Nguyen");
  });

  it("opens the results page without the term when submitted elsewhere", async () => {
    nav.pathname = "/candidates";
    const { search } = setup();
    await search("Nguyen");
    expect(nav.push).toHaveBeenCalledExactlyOnceWith("/search");
  });

  it("filters with multi-select facets, resets paging, and keeps a selected value with no count", async () => {
    const { search, queries, user } = setup((query) =>
      Response.json(page(query.getAll("stage").includes("applied") ? { facets: { ...page().facets, stage: [{ value: "interviewing", count: 1 }] } } : {})),
    );
    await search("Nguyen");
    await results();
    const stage = within(screen.getByRole("group", { name: "Stage" }));
    expect(stage.getByRole("checkbox", { name: /Applied/ })).not.toBeChecked();
    await user.click(stage.getByRole("checkbox", { name: /Applied/ }));
    await user.click(stage.getByRole("checkbox", { name: /Interviewing/ }));
    await waitFor(() => expect(queries.at(-1)?.getAll("stage")).toEqual(["applied", "interviewing"]));
    expect(queries.at(-1)?.get("cursor")).toBeNull();
    await waitFor(() => expect(stage.getByRole("checkbox", { name: /^Applied\s*0$/ })).toBeChecked());

    await user.click(within(screen.getByRole("group", { name: "Requisition" })).getByRole("checkbox", { name: /Backend Engineer/ }));
    await waitFor(() => expect(queries.at(-1)?.getAll("requisition_id")).toEqual(["req-1"]));
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    await waitFor(() => expect(Object.fromEntries(queries.at(-1)!)).toEqual({ q: "Nguyen", limit: "25" }));
  });

  it("shows the recommendation facet only when the API returns it", async () => {
    const { search } = setup(() => Response.json(page({ facets: { ...page().facets, recommendation: [{ value: "hire", count: 1 }] } })));
    await search("Nguyen");
    await results();
    expect(within(screen.getByRole("group", { name: "Latest recommendation" })).getByRole("checkbox", { name: /Hire/ })).toBeInTheDocument();
  });

  it("hides the recommendation facet when the API omits it", async () => {
    const { search } = setup();
    await search("Nguyen");
    await results();
    expect(screen.queryByRole("group", { name: "Latest recommendation" })).not.toBeInTheDocument();
  });

  it("pages forward and back with the cursor", async () => {
    const { search, queries, user } = setup((query) =>
      query.get("cursor") === "next-1"
        ? Response.json(page({ items: [item("c2")], total: 2 }))
        : Response.json(page({ next_cursor: "next-1", total: 2 })),
    );
    await search("Nguyen");
    await results();
    expect(screen.getByRole("button", { name: "Previous page" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Next page" }));
    expect(await screen.findByRole("link", { name: "Ha Nguyen c2" })).toBeInTheDocument();
    expect(queries.at(-1)?.get("cursor")).toBe("next-1");
    expect(screen.getByText("2 candidates · page 2")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Results for/ })).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Previous page" }));
    expect(await screen.findByRole("link", { name: "Ha Nguyen c1" })).toBeInTheDocument();
    expect(queries.at(-1)?.get("cursor")).toBeNull();
  });

  it("says when name matches were truncated", async () => {
    const { search } = setup(() => Response.json(page({ name_match_truncated: true })));
    await search("Nguyen");
    expect(await screen.findByText("Some name matches are not shown")).toBeInTheDocument();
  });

  it("shows an empty state when nothing matches", async () => {
    const { search } = setup(() => Response.json(page({ items: [], total: 0, facets: {} })));
    await search("Nobody");
    expect(await screen.findByText("No candidates match your search and filters.")).toBeInTheDocument();
  });

  it.each([
    [403, "forbidden", "Email search needs candidate:pii:read", "You don't have access", false],
    [422, "validation-error", "q has more than 10 words", "Check the highlighted fields", false],
    [503, "search-unavailable", "Search temporarily unavailable", "Service temporarily unavailable", true],
  ])("renders %i problems with the API's detail", async (status, slug, detail, title, retryable) => {
    const { search, fetch, user } = setup(() => problem(status, slug, detail));
    await search("ha@example.com");
    expect(await screen.findByText(title)).toBeInTheDocument();
    expect(screen.getByText(detail)).toBeInTheDocument();
    const retry = screen.queryByRole("button", { name: "Try again" });
    expect(retry !== null).toBe(retryable);
    if (retry) {
      await user.click(retry);
      await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
    }
  });

  it("says search is off when the API answers 404 for a flag-off tenant", async () => {
    const { search } = setup(() => problem(404, "not-found", "Resource not found"));
    await search("Nguyen");
    expect(await screen.findByText("Search is turned off")).toBeInTheDocument();
  });

  it("applies only the latest answer when a new search overtakes a slow one", async () => {
    let releaseSlow!: () => void;
    const slow = new Promise<void>((resolve) => (releaseSlow = resolve));
    const queries: string[] = [];
    const fetch = vi.fn(async (request: Request) => {
      const q = new URL(request.url).searchParams.get("q")!;
      queries.push(q);
      if (q === "first") await slow;
      return Response.json(page({ items: [item(q)] }));
    });
    const api = createApiClient({ baseUrl: "http://web.test/api/tf", fetch: fetch as unknown as typeof globalThis.fetch });
    const user = userEvent.setup();
    render(
      <SearchProvider>
        <HeaderSearch />
        <SearchResults api={api} />
      </SearchProvider>,
    );
    const box = screen.getByRole("searchbox");
    await user.type(box, "first{Enter}");
    await user.clear(box);
    await user.type(box, "second{Enter}");
    expect(await screen.findByRole("link", { name: "Ha Nguyen second" })).toBeInTheDocument();
    releaseSlow();
    await waitFor(() => expect(queries).toEqual(["first", "second"]));
    expect(screen.queryByRole("link", { name: "Ha Nguyen first" })).not.toBeInTheDocument();
  });
});
