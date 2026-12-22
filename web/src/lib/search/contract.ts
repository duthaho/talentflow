import type { components, operations } from "@/lib/api/schema";

export type SearchResponse = components["schemas"]["CandidateSearchResponse"];
export type SearchItem = components["schemas"]["SearchItem"];
export type FacetBucket = components["schemas"]["FacetBucket"];
export type SearchQuery = NonNullable<operations["search_candidates_v1_candidate_search_get"]["parameters"]["query"]>;

// An API older than the web (rolling deploy) omits `features.search`; reading that as off keeps the box hidden for flag-off tenants.
export function searchEnabled(features: Partial<Pick<components["schemas"]["Features"], "search">>): boolean {
  return features.search === true;
}
