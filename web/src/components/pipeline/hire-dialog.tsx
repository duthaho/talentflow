"use client";

import { useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { settle, type ApiClient } from "@/lib/api/client";
import { ifMatch, isStaleVersion } from "@/lib/api/precondition";
import type { ProblemDetails } from "@/lib/api/problem";
import type { Candidate } from "@/lib/pipeline/board-state";
import { startDateBounds } from "@/lib/onboarding/saga";

import { fieldError, TextField } from "./form-fields";

export function HireDialog({
  api,
  candidate,
  onClose,
  onHired,
  onStale,
  onFailed,
}: {
  api: ApiClient;
  candidate: Candidate | null;
  onClose: () => void;
  onHired: (candidate: Candidate) => void;
  onStale: (candidate: Candidate) => void;
  onFailed: (problem: ProblemDetails) => void;
}) {
  const [problem, setProblem] = useState<ProblemDetails | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const bounds = startDateBounds(new Date());

  function close() {
    setProblem(null);
    onClose();
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!candidate) return;
    const startDate = String(new FormData(event.currentTarget).get("start_date") ?? "").trim();
    setSubmitting(true);
    const result = await settle(
      api.PATCH("/v1/candidate-cases/{candidate_case_id}/stage", {
        params: { path: { candidate_case_id: candidate.id }, header: { "If-Match": ifMatch(candidate.version) } },
        body: startDate ? { target_stage: "hired", start_date: startDate } : { target_stage: "hired" },
      }),
    );
    setSubmitting(false);
    if (result.ok) {
      setProblem(null);
      onHired(result.data);
    } else if (result.problem.status === 422) {
      setProblem(result.problem);
    } else {
      setProblem(null);
      if (isStaleVersion(result.problem.status)) onStale(candidate);
      else onFailed(result.problem);
    }
  }

  const dateError = problem ? (fieldError(problem, "start_date") ?? problem.errors?.[0]?.detail ?? problem.detail ?? problem.title) : undefined;
  const name = candidate ? `${candidate.first_name} ${candidate.last_name}` : "";

  return (
    <Dialog open={candidate !== null} onOpenChange={(open) => !open && close()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Hire candidate</DialogTitle>
          <DialogDescription>
            Move {name} to Hired. The start date sets when onboarding tasks are due; leave it empty to use 14 days after today.
          </DialogDescription>
        </DialogHeader>
        {/* noValidate: the API owns the date range (UTC today to +365) and its 422 is shown on the field. */}
        <form noValidate onSubmit={submit} className="grid gap-3">
          <TextField
            id="hire-start-date"
            name="start_date"
            type="date"
            label="Start date (optional)"
            min={bounds.min}
            max={bounds.max}
            error={dateError}
          />
          <p className="text-xs text-muted-foreground">
            Between {bounds.min} and {bounds.max} (UTC).
          </p>
          <DialogFooter>
            <DialogClose asChild>
              <Button type="button" variant="outline">
                Cancel
              </Button>
            </DialogClose>
            <Button type="submit" disabled={submitting}>
              {submitting ? "Hiring…" : "Hire"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
