"use client";

import { createContext, useContext, useMemo, useState, type ReactNode } from "react";

import type { Filters } from "./search";

// The term lives only here, in the app layout's React state, so it survives client navigation
// (submit → results → detail → back) without ever touching the URL or history (DUTH-66 AC8).
export type SearchState = { term: string; filters: Filters; cursors: (string | null)[]; submission: number };

type SearchContextValue = {
  state: SearchState | null;
  submit: (term: string) => void;
  setFilters: (filters: Filters) => void;
  setCursors: (cursors: (string | null)[]) => void;
};

const SearchContext = createContext<SearchContextValue | null>(null);

export function SearchProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<SearchState | null>(null);
  const value = useMemo<SearchContextValue>(
    () => ({
      state,
      submit: (term) => setState((current) => ({ term, filters: {}, cursors: [null], submission: (current?.submission ?? 0) + 1 })),
      setFilters: (filters) => setState((current) => current && { ...current, filters, cursors: [null] }),
      setCursors: (cursors) => setState((current) => current && { ...current, cursors }),
    }),
    [state],
  );
  return <SearchContext.Provider value={value}>{children}</SearchContext.Provider>;
}

export function useSearch(): SearchContextValue {
  const value = useContext(SearchContext);
  if (!value) throw new Error("useSearch needs a SearchProvider");
  return value;
}
