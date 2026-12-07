import { useEffect, useRef, useState } from "react";
import type { MutableRefObject } from "react";
import { ApiError, getWorksheet, getWorksheets, watchJob } from "./client";
import type { Job, Worksheet, WorksheetSummary } from "./client";

/** Why the last generation left problems without a draft, by problem id. */
export type Missed = Record<string, Job["missed"][number]>;

export function missedById(job: Job): Missed {
  return Object.fromEntries(job.missed.map((item) => [item.problemId, item]));
}

/** Drafts the server saved while the teacher kept working: problems still without a solution on screen take the
 * server's draft. The revision stays the one the teacher's edits are based on; the server accepts a save from it
 * when only new drafts came in between. */
export function withArrivedDrafts(local: Worksheet, saved: Worksheet): Worksheet {
  const arrived = new Map(saved.problems.filter((p) => p.solution).map((p) => [p.id, p.solution]));
  return { ...local, problems: local.problems.map((p) => (!p.solution && arrived.get(p.id) ? { ...p, solution: arrived.get(p.id) ?? null } : p)) };
}

type Handlers = {
  /** The worksheet on screen; a result for any other worksheet is dropped. */
  activeId: MutableRefObject<string | null>;
  /** Unsaved edits at the moment the job finishes keep the local worksheet; only new drafts are merged in. */
  dirtyRef: MutableRefObject<boolean>;
  setError: (message: string | null) => void;
  /** A failed request's error; the workspace decides how to show it. */
  report: (cause: ApiError) => void;
  /** Drafts that arrived while the job is still running (or when local edits must survive its end). */
  showArrived: (saved: Worksheet) => void;
  /** The finished job's worksheet replaces the local one. */
  showFinished: (saved: Worksheet) => void;
  setWorksheets: (worksheets: WorksheetSummary[]) => void;
};

/** Follows the server job of the open worksheet: each finished problem's draft is shown as it arrives, and the
 * final worksheet replaces the local one when the job ends. */
export function useJobWatch(handlers: Handlers) {
  const [job, setJob] = useState<Job | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [loadingResult, setLoadingResult] = useState(false);
  const [missed, setMissed] = useState<Missed>({});
  /** The progress stream dropped and is being reopened (or polled); the server's work goes on meanwhile. */
  const [reconnecting, setReconnecting] = useState(false);
  const latest = useRef(handlers);
  latest.current = handlers;

  useEffect(() => {
    if (!jobId) { setReconnecting(false); return; }
    // Each finished problem's draft is shown as it arrives, so the teacher can review it while the rest are made.
    const arrive = (worksheetId: string) => getWorksheet(worksheetId).then((saved) => {
      if (latest.current.activeId.current !== saved.id) return;
      latest.current.showArrived(saved);
    }).catch(() => undefined);
    let settled = false;
    return watchJob(jobId, (update) => {
      if (settled) return;
      setReconnecting(false);
      const finished = update.state === "completed" || update.state === "failed";
      // The result card appears together with the drafts it announces, not a moment before them (UC-E02); until
      // then the running card stays, still connected (no 작업 다시 열기 flash).
      if (!finished) setJob(update);
      const announce = () => { setJob(update); setJobId(null); };
      // A problem that failed is on the job the moment it fails: its reason shows now, not when the job ends.
      if (update.kind === "generate") setMissed(missedById(update));
      if (update.state === "running" && update.kind === "generate" && update.completed > 0) void arrive(update.worksheetId);
      if (finished) {
        settled = true;
        if (update.kind === "generate" && latest.current.dirtyRef.current) { void arrive(update.worksheetId).finally(announce); return; }
        setLoadingResult(true);
        getWorksheet(update.worksheetId).then((saved) => {
          if (latest.current.activeId.current === saved.id) latest.current.showFinished(saved);
        }).catch((cause: unknown) => { if (cause instanceof ApiError) latest.current.report(cause); else throw cause; })
          .finally(() => { setLoadingResult(false); announce(); });
        // Problem counts in the list change after transcription.
        getWorksheets().then((result) => latest.current.setWorksheets(result.worksheets)).catch(() => undefined);
      }
    }, (cause) => {
      // A dropped connection reopens on its own (the server resends the state); the card says so without an alert.
      if (cause.code === "event_connection") { setReconnecting(true); return; }
      setReconnecting(false);
      latest.current.report(cause);
      // The job is gone (a restart) or unreadable: the stream ends and 작업 다시 열기 shows the saved result.
      if (cause.code === "invalid_event" || cause.code === "not_found") setJobId(null);
    });
  }, [jobId]);

  return { job, setJob, jobId, setJobId, loadingResult, missed, setMissed, reconnecting };
}
