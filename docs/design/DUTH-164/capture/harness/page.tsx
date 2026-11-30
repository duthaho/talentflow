import { AppShell } from "@/components/app-shell/app-shell";
import { PageHeader } from "@/components/app-shell/page-header";
import type { Actor } from "@/lib/actor/actor";

import { Fixture } from "./fixtures";

const ACTOR: Actor = {
  userId: "00000000-0000-4000-8000-000000000012",
  email: "recruiter@example.test",
  displayName: "Sample Recruiter",
  tenantId: "00000000-0000-4000-8000-000000000001",
  tenantName: "Sample Tenant",
  role: "tenant_admin",
  permissions: ["tenant:read", "candidate:transition", "candidate:create", "requisition:create", "audit:read", "report:read", "candidate:attachment", "retention:manage", "interview:manage"],
  features: { onboarding: false, webhooks: { enabled: false, deliveryPaused: false } },
};

const HEADERS: Record<string, [string, string]> = {
  board: ["Candidates", "Drag a candidate to the next stage, or use its Move to menu."],
  candidate: ["Candidates", "Candidate case, documents and audit timeline."],
  offers: ["Offers", "Create offers and decide the approval steps waiting on you."],
  reports: ["Reports", "Aggregate pipeline counts for your tenant. No candidate details are shown."],
};

export default async function CapturePage({ params }: { params: Promise<{ screen: string }> }) {
  const { screen } = await params;
  const [title, description] = HEADERS[screen] ?? ["", ""];
  return (
    <AppShell actor={ACTOR}>
      {screen !== "candidate" && <PageHeader title={title} description={description} />}
      <Fixture screen={screen} />
    </AppShell>
  );
}
