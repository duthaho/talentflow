import type { components, operations } from "@/lib/api/schema";

export type SearchResponse = components["schemas"]["CandidateSearchResponse"];
export type SearchItem = components["schemas"]["SearchItem"];
export type FacetBucket = components["schemas"]["FacetBucket"];
export type SearchQuery = NonNullable<operations["search_candidates_v1_candidate_search_get"]["parameters"]["query"]>;

// GET /v1/me does not report release.search.candidates yet (DUTH-274 asks the API for `features.search`).
// Until schema.ts carries the field, a missing value reads as off so the box never shows for a flag-off tenant.
export type MeFeatures = components["schemas"]["Features"] & { search?: boolean };

export function searchEnabled(features: MeFeatures): boolean {
  return features.search === true;
}
