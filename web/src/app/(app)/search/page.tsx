import { PageHeader } from "@/components/app-shell/page-header";
import { ProblemView } from "@/components/problem/problem-view";
import { SearchResults } from "@/components/search/search-results";
import { can } from "@/lib/actor/actor";
import { getCurrentActor } from "@/lib/actor/current-actor";
import { PROBLEM_TYPE_BASE } from "@/lib/api/problem";

export default async function SearchPage() {
  const result = await getCurrentActor();
  if (!result.ok) return <ProblemView problem={result.problem} />;
  if (!can(result.actor, "tenant:read")) {
    return (
      <ProblemView
        problem={{ type: `${PROBLEM_TYPE_BASE}forbidden`, title: "Forbidden", status: 403, detail: "Your role cannot search candidates. Ask a tenant admin if you need access." }}
      />
    );
  }
  return (
    <>
      <PageHeader title="Search" description="Candidates matching your search. The search term is never saved in the address bar or history." />
      <SearchResults />
    </>
  );
}
