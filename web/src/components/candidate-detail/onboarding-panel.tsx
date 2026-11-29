"use client";

import { Ban, CircleAlert, CircleCheck, RefreshCw, RotateCcw } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { settle, type ApiClient } from "@/lib/api/client";
import { ifMatch } from "@/lib/api/precondition";
import { describeProblem, isFeatureDisabled, type ProblemDetails } from "@/lib/api/problem";
import { formatTimestamp } from "@/lib/candidates/detail";
import {
  ACTION_LABELS,
  COMPENSATION_STATUS_LABELS,
  formatDate,
  isActive,
  SAGA_STATUS_LABELS,
  statusTone,
  STEP_LABELS,
  STEP_STATUS_LABELS,
  WARNING_LABELS,
  type OnboardingSaga,
  type OnboardingStep,
  type SagaAction,
  type SagaStatus,
} from "@/lib/onboarding/saga";

import { Panel, PanelProblem } from "./panel";

export const POLL_INTERVAL_MS = 3_000;
// A hire made before the gate was on, or skipped during a flagd outage, never gets a saga (spec AC9, R6).
export const START_WAIT_POLLS = 20;

type State =
  | { status: "loading" }
  | { status: "absent" }
  | { status: "ready"; saga: OnboardingSaga }
  | { status: "error"; problem: ProblemDetails };

type Feedback = { tone: "success" | "error"; text: string };

function isSagaStatus(value: unknown): value is SagaStatus {
  return typeof value === "string" && value in SAGA_STATUS_LABELS;
}

function actionFeedback(action: SagaAction, problem: ProblemDetails): Feedback {
  const { verb } = ACTION_LABELS[action];
  if (problem.status === 412) {
    return { tone: "error", text: `Someone else changed this onboarding before your ${verb} was applied. The latest state is shown below; check it and try again if still needed.` };
  }
  if (problem.status === 409) {
    const current = (problem as { current_status?: unknown }).current_status;
    const state = isSagaStatus(current) ? `it is now ${SAGA_STATUS_LABELS[current].toLowerCase()}` : "its state has changed";
    return { tone: "error", text: `This onboarding can't be ${verb === "retry" ? "retried" : "cancelled"}: ${state}. The latest state is shown below.` };
  }
  if (problem.status === 403 && isFeatureDisabled(problem)) {
    return { tone: "error", text: "Onboarding is turned off for your organization, so it can't be changed. Its history stays visible." };
  }
  const view = describeProblem(problem);
  return { tone: "error", text: `${view.title}. ${view.description}${view.correlationId ? ` Reference: ${view.correlationId}` : ""}` };
}

export function OnboardingPanel({
  api,
  candidateCaseId,
  featureEnabled,
  hired,
}: {
  api: ApiClient;
  candidateCaseId: string;
  featureEnabled: boolean;
  hired: boolean;
}) {
  const [state, setState] = useState<State>({ status: "loading" });
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [pending, setPending] = useState<SagaAction | null>(null);
  const [confirmCancel, setConfirmCancel] = useState(false);
  const [startPolls, setStartPolls] = useState(0);
  const generation = useRef(0);

  const fetchState = useCallback(async (): Promise<State> => {
    const result = await settle(api.GET("/v1/candidate-cases/{candidate_case_id}/onboarding", { params: { path: { candidate_case_id: candidateCaseId } } }));
    if (result.ok) return { status: "ready", saga: result.data };
    return result.problem.status === 404 ? { status: "absent" } : { status: "error", problem: result.problem };
  }, [api, candidateCaseId]);

  const load = useCallback(async () => {
    const run = ++generation.current;
    const next = await fetchState();
    if (run === generation.current) setState(next);
  }, [fetchState]);

  useEffect(() => {
    let active = true;
    void fetchState().then((next) => {
      if (active) setState(next);
    });
    return () => {
      active = false;
    };
  }, [fetchState]);

  const awaitingSaga = state.status === "absent" && featureEnabled && hired;
  const waitingForStart = awaitingSaga && startPolls < START_WAIT_POLLS;
  const polling = (state.status === "ready" && isActive(state.saga.status)) || waitingForStart;
  useEffect(() => {
    if (!polling || pending) return;
    const timer = setTimeout(() => {
      if (waitingForStart) setStartPolls((count) => count + 1);
      void load();
    }, POLL_INTERVAL_MS);
    return () => clearTimeout(timer);
  }, [polling, waitingForStart, pending, state, load]);

  function refreshAbsent() {
    setStartPolls(0);
    void load();
  }

  if (state.status === "absent" && !featureEnabled) return null;

  async function act(action: SagaAction) {
    if (state.status !== "ready" || pending) return;
    const saga = state.saga;
    setConfirmCancel(false);
    setPending(action);
    setFeedback(null);
    const options = {
      params: {
        path: { saga_id: saga.id },
        header: { "If-Match": ifMatch(saga.version), "Idempotency-Key": crypto.randomUUID() },
      },
    };
    const result = await settle(
      action === "retry"
        ? api.POST("/v1/onboarding-sagas/{saga_id}/retry", options)
        : api.POST("/v1/onboarding-sagas/{saga_id}/cancel", options),
    );
    if (result.ok) {
      generation.current++;
      setState({ status: "ready", saga: result.data });
      setFeedback({ tone: "success", text: ACTION_LABELS[action].done });
    } else {
      setFeedback(actionFeedback(action, result.problem));
      await load();
    }
    setPending(null);
  }

  const saga = state.status === "ready" ? state.saga : null;
  const controls = saga && (saga.actions.can_retry || saga.actions.can_cancel) && (
    <div className="flex flex-wrap gap-2">
      {saga.actions.can_retry && (
        <Button size="sm" onClick={() => void act("retry")} disabled={pending !== null}>
          <RotateCcw aria-hidden />
          {pending === "retry" ? "Retrying…" : "Retry onboarding"}
        </Button>
      )}
      {saga.actions.can_cancel && (
        <Button size="sm" variant="outline" onClick={() => setConfirmCancel(true)} disabled={pending !== null}>
          <Ban aria-hidden />
          {pending === "cancel" ? "Cancelling…" : "Cancel onboarding"}
        </Button>
      )}
    </div>
  );

  return (
    <Panel id="onboarding" title="Onboarding" busy={state.status === "loading"} actions={controls}>
      {state.status === "loading" && <Skeleton className="h-24" />}
      {state.status === "error" && <PanelProblem problem={state.problem} what="onboarding" onRetry={() => void load()} />}
      {state.status === "absent" && (
        <p className="text-sm text-muted-foreground">
          {!hired
            ? "Onboarding starts when the candidate is hired."
            : waitingForStart
              ? "Onboarding is starting. This panel updates automatically."
              : "No onboarding was started for this hire."}
        </p>
      )}
      {awaitingSaga && !waitingForStart && (
        <Button size="sm" variant="ghost" onClick={refreshAbsent}>
          <RefreshCw aria-hidden />
          Refresh
        </Button>
      )}
      {feedback && (
        <p
          role={feedback.tone === "error" ? "alert" : "status"}
          className={`flex items-start gap-2 rounded-lg border p-3 text-sm ${feedback.tone === "error" ? "border-destructive/30 text-destructive" : ""}`}
        >
          {feedback.tone === "error" ? <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" /> : <CircleCheck aria-hidden className="mt-0.5 size-4 shrink-0" />}
          <span>{feedback.text}</span>
        </p>
      )}
      {saga && <SagaView saga={saga} />}
      {saga && !isActive(saga.status) && (
        <Button size="sm" variant="ghost" onClick={() => void load()}>
          <RefreshCw aria-hidden />
          Refresh
        </Button>
      )}

      <Dialog open={confirmCancel} onOpenChange={setConfirmCancel}>
        <DialogContent role="alertdialog">
          <DialogHeader>
            <DialogTitle>Cancel onboarding?</DialogTitle>
            <DialogDescription>
              Completed steps are undone in reverse order: the employee record and account are removed. The candidate stays hired.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <DialogClose asChild>
              <Button variant="outline">Keep onboarding</Button>
            </DialogClose>
            <Button variant="destructive" onClick={() => void act("cancel")}>
              Cancel onboarding
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Panel>
  );
}

function SagaView({ saga }: { saga: OnboardingSaga }) {
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant={statusTone(saga.status)} aria-label={`Onboarding status: ${SAGA_STATUS_LABELS[saga.status]}`}>
          {SAGA_STATUS_LABELS[saga.status]}
        </Badge>
        {saga.attempt > 1 && <span className="text-xs text-muted-foreground">Attempt {saga.attempt}</span>}
      </div>
      <dl className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-[auto_1fr]">
        <dt className="text-muted-foreground">Start date</dt>
        <dd>
          <time dateTime={saga.start_date}>{formatDate(saga.start_date)}</time>
        </dd>
        <dt className="text-muted-foreground">Started</dt>
        <dd>
          <time dateTime={saga.started_at}>{formatTimestamp(saga.started_at)}</time>
        </dd>
        <dt className="text-muted-foreground">Finished</dt>
        <dd>{saga.finished_at ? <time dateTime={saga.finished_at}>{formatTimestamp(saga.finished_at)}</time> : "—"}</dd>
      </dl>
      {saga.warning && (
        <p className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm">{WARNING_LABELS[saga.warning]}</p>
      )}
      {saga.status === "compensation_failed" && (
        <p className="rounded-lg border border-destructive/30 p-3 text-sm text-destructive">
          Undoing a step failed, so automatic progress stopped. An operator must clean up manually (see the onboarding runbook).
        </p>
      )}
      <div className="space-y-1.5">
        <h3 className="text-sm font-medium">Steps</h3>
        <ol aria-label="Onboarding steps" className="space-y-2">
          {saga.steps.map((step) => (
            <StepItem key={step.step} step={step} />
          ))}
        </ol>
      </div>
      <div className="space-y-1.5">
        <h3 className="text-sm font-medium">Day-1 tasks</h3>
        {saga.tasks.length === 0 ? (
          <p className="text-sm text-muted-foreground">No tasks scheduled yet.</p>
        ) : (
          <ul aria-label="Onboarding tasks" className="divide-y rounded-lg border text-sm">
            {saga.tasks.map((task) => (
              <li key={task.key} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
                <span className={task.status === "cancelled" ? "text-muted-foreground line-through" : ""}>{task.title}</span>
                <span className="text-xs text-muted-foreground">
                  {task.status === "cancelled" ? "Cancelled · " : "Due "}
                  <time dateTime={task.due_date}>{formatDate(task.due_date)}</time>
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

function StepItem({ step }: { step: OnboardingStep }) {
  const label = STEP_LABELS[step.step];
  const status = STEP_STATUS_LABELS[step.status];
  const compensation = step.compensation_status ? COMPENSATION_STATUS_LABELS[step.compensation_status] : null;
  return (
    <li data-step={step.step} aria-label={`${label}: ${status}${compensation ? `, ${compensation}` : ""}`} className="space-y-1 rounded-lg border p-3 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-medium">{label}</span>
        <span className="flex flex-wrap gap-1.5">
          <Badge variant={step.status === "failed" ? "destructive" : step.status === "succeeded" ? "default" : "secondary"}>{status}</Badge>
          {compensation && <Badge variant={step.compensation_status === "failed" ? "destructive" : "outline"}>{compensation}</Badge>}
        </span>
      </div>
      <dl className="flex flex-wrap gap-x-4 gap-y-0.5 text-xs text-muted-foreground">
        <div className="flex gap-1">
          <dt>Attempts</dt>
          <dd>{step.attempts}</dd>
        </div>
        {step.last_error && (
          <div className="flex gap-1">
            <dt>Last error</dt>
            <dd>
              <code>{step.last_error}</code>
            </dd>
          </div>
        )}
        {step.next_attempt_at && (
          <div className="flex gap-1">
            <dt>Next attempt</dt>
            <dd>
              <time dateTime={step.next_attempt_at}>{formatTimestamp(step.next_attempt_at)}</time>
            </dd>
          </div>
        )}
        {step.completed_at && (
          <div className="flex gap-1">
            <dt>Completed</dt>
            <dd>
              <time dateTime={step.completed_at}>{formatTimestamp(step.completed_at)}</time>
            </dd>
          </div>
        )}
      </dl>
    </li>
  );
}
