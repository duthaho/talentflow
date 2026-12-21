import { RECOMMENDATION_LABELS } from "@/lib/interviews/format";
import { STATUS_LABELS } from "@/lib/offers/format";
import { STAGE_LABELS, isStage } from "@/lib/pipeline/stages";

import type { FacetBucket, SearchQuery } from "./contract";

export const SEARCH_PAGE_SIZE = 25;
export const TERM_MIN = 2;
export const TERM_MAX = 100;
export const TERM_MAX_WORDS = 10;

export const FACETS = [
  { key: "stage", param: "stage", label: "Stage" },
  { key: "requisition", param: "requisition_id", label: "Requisition" },
  { key: "source", param: "source", label: "Source" },
  { key: "offer_status", param: "offer_status", label: "Offer" },
  { key: "recommendation", param: "recommendation", label: "Latest recommendation" },
] as const;

export type FacetKey = (typeof FACETS)[number]["key"];
export type Filters = Partial<Record<FacetKey, string[]>>;

const SOURCE_LABELS: Record<string, string> = { staff: "Added by staff", careers: "Careers page" };
const OFFER_LABELS: Record<string, string> = { none: "No offer", ...STATUS_LABELS };
const MATCH_LABELS: Record<string, string> = { name: "Name", email: "Email", requisition: "Requisition" };

const CONTROL = /[\u0000-\u001f\u007f-\u009f]/;

export function validateTerm(raw: string): { ok: true; term: string } | { ok: false; error: string } {
  const term = raw.trim();
  if (term.length < TERM_MIN) return { ok: false, error: `Enter at least ${TERM_MIN} characters.` };
  if (term.length > TERM_MAX) return { ok: false, error: `Use at most ${TERM_MAX} characters.` };
  if (CONTROL.test(term)) return { ok: false, error: "Remove control characters." };
  if (term.split(/\s+/).length > TERM_MAX_WORDS) return { ok: false, error: `Use at most ${TERM_MAX_WORDS} words.` };
  return { ok: true, term };
}

export function toQuery(term: string, filters: Filters, cursor: string | null): SearchQuery {
  const query: Record<string, unknown> = { q: term, limit: SEARCH_PAGE_SIZE };
  for (const facet of FACETS) {
    const values = filters[facet.key];
    if (values?.length) query[facet.param] = values;
  }
  if (cursor) query.cursor = cursor;
  return query as SearchQuery;
}

export function toggleFilter(filters: Filters, key: FacetKey, value: string): Filters {
  const current = filters[key] ?? [];
  const next = current.includes(value) ? current.filter((item) => item !== value) : [...current, value];
  const rest = { ...filters };
  delete rest[key];
  return next.length ? { ...rest, [key]: next } : rest;
}

// A selected value the latest response no longer counts stays visible at 0 so it can be cleared.
export function facetOptions(buckets: FacetBucket[] | undefined, selected: string[] = []): FacetBucket[] {
  const options = [...(buckets ?? [])];
  for (const value of selected) if (!options.some((bucket) => bucket.value === value)) options.push({ value, count: 0 });
  return options;
}

export function facetLabel(key: FacetKey, bucket: Pick<FacetBucket, "value" | "label">): string {
  switch (key) {
    case "stage":
      return isStage(bucket.value) ? STAGE_LABELS[bucket.value] : bucket.value;
    case "requisition":
      return bucket.label || bucket.value;
    case "source":
      return SOURCE_LABELS[bucket.value] ?? bucket.value;
    case "offer_status":
      return OFFER_LABELS[bucket.value] ?? bucket.value;
    case "recommendation":
      return RECOMMENDATION_LABELS[bucket.value as keyof typeof RECOMMENDATION_LABELS] ?? bucket.value;
  }
}

export function stageLabel(stage: string): string {
  return isStage(stage) ? STAGE_LABELS[stage] : stage;
}

export function offerLabel(status: string | null): string {
  return OFFER_LABELS[status ?? "none"] ?? status ?? "No offer";
}

export function matchLabel(field: string): string {
  return MATCH_LABELS[field] ?? field;
}
