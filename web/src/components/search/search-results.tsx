"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";

import { FormProblem } from "@/components/pipeline/form-fields";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { browserApi, settle, type ApiClient, type ApiResult } from "@/lib/api/client";
import type { SearchResponse } from "@/lib/search/contract";
import { useSearch, type SearchState } from "@/lib/search/search-context";
import { FACETS, facetLabel, facetOptions, matchLabel, offerLabel, stageLabel, toQuery, toggleFilter } from "@/lib/search/search";

type Load = { key: string; result: ApiResult<SearchResponse> };

function requestKey(state: SearchState, retries: number): string {
  return JSON.stringify([state.submission, state.term, state.filters, state.cursors.at(-1), retries]);
}

export function SearchResults({ api: injectedApi }: { api?: ApiClient }) {
  const api = useMemo(() => injectedApi ?? browserApi(), [injectedApi]);
  const { state, setFilters, setCursors } = useSearch();
  const [load, setLoad] = useState<Load | null>(null);
  const [facetSource, setFacetSource] = useState<{ submission: number; data: SearchResponse } | null>(null);
  const [retries, setRetries] = useState(0);
  const heading = useRef<HTMLHeadingElement>(null);
  const key = state ? requestKey(state, retries) : null;

  useEffect(() => {
    if (!state || !key) return;
    const controller = new AbortController();
    void settle(api.GET("/v1/candidate-search", { params: { query: toQuery(state.term, state.filters, state.cursors.at(-1) ?? null) }, signal: controller.signal })).then(
      (result) => {
        if (controller.signal.aborted) return;
        setLoad({ key, result });
        if (result.ok) setFacetSource({ submission: state.submission, data: result.data });
      },
    );
    return () => controller.abort();
    // `key` captures every input of the request.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, key]);

  if (!state) {
    return (
      <p className="rounded-lg border border-dashed p-8 text-center text-muted-foreground">
        Search by requisition title or department, a whole name word, or an exact email in the box at the top of the page.
      </p>
    );
  }

  const current = load && load.key === key ? load.result : null;
  const filters = state.filters;
  const page = state.cursors.length;
  // Facets keep the last answer for this submission while a filter change loads, so the checkboxes do not flicker.
  const lastResponse = facetSource?.submission === state.submission ? facetSource.data : null;

  function goTo(cursors: (string | null)[]) {
    setCursors(cursors);
    heading.current?.focus();
  }

  return (
    <div className="grid gap-6 lg:grid-cols-[16rem_minmax(0,1fr)]">
      <aside aria-label="Filters" className="space-y-4">
        {lastResponse ? (
          FACETS.filter((facet) => facet.key in lastResponse.facets).map((facet) => {
            const selected = filters[facet.key] ?? [];
            const options = facetOptions(lastResponse.facets[facet.key], selected);
            return (
              <fieldset key={facet.key} className="space-y-1.5">
                <legend className="mb-1 text-sm font-medium">{facet.label}</legend>
                {options.length === 0 && <p className="text-xs text-muted-foreground">No values</p>}
                {options.map((bucket) => (
                  <label key={bucket.value} className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      className="size-4"
                      checked={selected.includes(bucket.value)}
                      onChange={() => setFilters(toggleFilter(filters, facet.key, bucket.value))}
                    />
                    <span className="min-w-0 flex-1 truncate">{facetLabel(facet.key, bucket)}</span>
                    <span className="text-xs tabular-nums text-muted-foreground">{bucket.count}</span>
                  </label>
                ))}
              </fieldset>
            );
          })
        ) : (
          <Skeleton className="h-40" />
        )}
        {Object.keys(filters).length > 0 && (
          <Button variant="outline" size="sm" onClick={() => setFilters({})}>
            Clear filters
          </Button>
        )}
      </aside>

      <section aria-labelledby="search-results-heading" aria-busy={!current} className="min-w-0 space-y-4">
        <h2 id="search-results-heading" ref={heading} tabIndex={-1} className="text-lg font-semibold outline-none">
          Results for “{state.term}”
        </h2>
        {!current && (
          <div className="space-y-2" role="status" aria-label="Loading results">
            {[0, 1, 2].map((row) => (
              <Skeleton key={row} className="h-16" />
            ))}
          </div>
        )}
        {current && !current.ok && <ResultProblem result={current} onRetry={() => setRetries((count) => count + 1)} />}
        {current?.ok && (
          <>
            <p role="status" className="text-sm text-muted-foreground">
              {current.data.total === 1 ? "1 candidate" : `${current.data.total} candidates`}
              {page > 1 && ` · page ${page}`}
            </p>
            {current.data.name_match_truncated && (
              <Alert>
                <AlertTitle>Some name matches are not shown</AlertTitle>
                <AlertDescription>A name word in your search matches too many candidates. Add another word or a filter to narrow it down.</AlertDescription>
              </Alert>
            )}
            {current.data.items.length === 0 ? (
              <p className="rounded-lg border border-dashed p-8 text-center text-muted-foreground">
                {page > 1 ? "No more candidates." : "No candidates match your search and filters."}
              </p>
            ) : (
              <ol aria-label="Candidates" className="divide-y rounded-lg border">
                {current.data.items.map((item) => (
                  <li key={item.id} className="flex flex-wrap items-start justify-between gap-2 p-4">
                    <div className="min-w-0">
                      <Link href={`/candidates/${item.id}`} className="font-medium underline-offset-4 hover:underline">
                        {item.first_name} {item.last_name}
                      </Link>
                      <p className="truncate text-sm text-muted-foreground">{item.email}</p>
                      <p className="text-sm">
                        {item.requisition.title}
                        <span className="text-muted-foreground"> · {item.requisition.department}</span>
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge variant="secondary">{stageLabel(item.stage)}</Badge>
                      {item.offer_status && <Badge variant="outline">Offer: {offerLabel(item.offer_status)}</Badge>}
                      {item.matched_on.length > 0 && (
                        <span className="text-xs text-muted-foreground">Matched on {item.matched_on.map(matchLabel).join(", ")}</span>
                      )}
                    </div>
                  </li>
                ))}
              </ol>
            )}
            {(page > 1 || current.data.next_cursor) && (
              <nav aria-label="Result pages" className="flex justify-between gap-2">
                <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => goTo(state.cursors.slice(0, -1))}>
                  Previous page
                </Button>
                <Button variant="outline" size="sm" disabled={!current.data.next_cursor} onClick={() => goTo([...state.cursors, current.data.next_cursor])}>
                  Next page
                </Button>
              </nav>
            )}
          </>
        )}
      </section>
    </div>
  );
}

function ResultProblem({ result, onRetry }: { result: Extract<ApiResult<SearchResponse>, { ok: false }>; onRetry: () => void }) {
  const { problem } = result;
  if (problem.status === 404) {
    return (
      <Alert>
        <AlertTitle>Search is turned off</AlertTitle>
        <AlertDescription>Candidate search is not enabled for your organization.</AlertDescription>
      </Alert>
    );
  }
  return (
    <div className="space-y-3">
      <FormProblem problem={problem} />
      {problem.status !== 403 && problem.status !== 422 && (
        <Button variant="outline" size="sm" onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  );
}
