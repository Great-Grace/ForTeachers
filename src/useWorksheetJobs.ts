import { ApiError, cancelJob as cancelJobRequest, generateWorksheet, getJob, transcribeWorksheet } from "./client";
import type { Job, Worksheet, WorksheetSummary } from "./client";
import { useJobWatch, withArrivedDrafts } from "./useJobWatch";
import type { WorksheetDocument } from "./useWorksheetDocument";

const running = (job: Job | null) => job?.state === "queued" || job?.state === "running";

/** Transcription replaces page placeholders with new problems; the selection stays when it still exists. */
const keptSelection = (saved: Worksheet) => (current: string | null) =>
  saved.problems.some((p) => p.id === current) ? current : saved.problems[0]?.id ?? null;

type Outside = {
  readonly doc: WorksheetDocument;
  readonly setError: (message: string | null) => void;
  readonly setWorksheets: (worksheets: WorksheetSummary[]) => void;
  /** A generation has started: the screen moves to where its drafts arrive. */
  readonly onGenerating: () => void;
};

/** The server job of the open worksheet: starting one (reading pages, making explanations), following it, and
 * stopping it. What a job saves goes into the document as it arrives. */
export function useWorksheetJobs({ doc, setError, setWorksheets, onGenerating }: Outside) {
  const { worksheet, activeId, dirtyRef, report, run, persist } = doc;
  const watch = useJobWatch({
    activeId, dirtyRef, setError, report, setWorksheets,
    showArrived: (saved) => {
      doc.setSavedWorksheet(saved);
      doc.setWorksheet((local) => (local && local.id === saved.id ? withArrivedDrafts(local, saved) : local));
    },
    showFinished: (saved) => {
      doc.setSavedWorksheet(saved);
      doc.setWorksheet(saved);
      doc.setDirty(false);
      doc.setSelectedId(keptSelection(saved));
    },
  });
  const { job, setJob, setJobId, setMissed } = watch;

  /** Starts a server job on the saved worksheet and watches it; the worksheet is persisted first. */
  const startJob = (label: string, begin: (saved: Worksheet) => Promise<{ jobId: string }>, after?: () => void) => {
    if (!worksheet) return;
    const current = worksheet;
    activeId.current = current.id;
    void run(label, async () => {
      const saved = await persist(current);
      const result = await begin(saved);
      setJob(await getJob(result.jobId));
      after?.();
      setJobId(result.jobId);
    });
  };
  const generate = () => startJob("해설 제작 준비 중",
    (saved) => generateWorksheet(saved, saved.problems.filter((item) => !item.solution).map((item) => item.id)),
    // The last job's failures leave with it: the problems it missed are being made again.
    () => { setMissed({}); onGenerating(); });
  const transcribe = () => startJob("쪽 읽기 준비 중", transcribeWorksheet);
  /** Stops the running job; what it made so far stays, and its end arrives through the job stream like any other.
      A job that ended meanwhile (409) needs no notice: its result card is on its way. */
  const cancelJob = async () => {
    if (!job || !running(job)) return;
    try { setJob(await cancelJobRequest(job.id)); }
    catch (cause) {
      if (!(cause instanceof ApiError)) throw cause;
      if (cause.code !== "job_finished") report(cause);
    }
  };
  return { ...watch, generating: running(job), generate, transcribe, cancelJob };
}

export type WorksheetJobs = ReturnType<typeof useWorksheetJobs>;
