import { useState } from "react";
import { ApiError, createWorksheet, deleteWorksheet, detectFigures, getJob, getWorksheet, newProblem, restoreWorksheet, uploadSource } from "./client";
import type { Worksheet, WorksheetSummary } from "./client";
import { missedById } from "./useJobWatch";
import { fileProblem } from "./worksheetFiles";
import { UPLOAD_LABEL } from "./worksheet-stage";
import type { Stage } from "./worksheet-stage";
import { SAVE_PROMPT } from "./workspace-messages";
import type { WorksheetDocument } from "./useWorksheetDocument";
import type { WorksheetJobs } from "./useWorksheetJobs";

/** A dated default title tells two worksheets apart, unlike the uploaded file's stem (DESIGN 6.0); a second one
 * on the same day gets a number. A named start (the built-in sample) numbers its own name the same way. */
function newTitle(worksheets: WorksheetSummary[], name?: string) {
  const today = new Date();
  const base = name ?? `${today.getMonth() + 1}월 ${today.getDate()}일 해설지`;
  const taken = new Set(worksheets.map((item) => item.title));
  let title = base;
  for (let n = 2; taken.has(title); n += 1) title = `${base} ${n}`;
  return title;
}

/** The step a worksheet opens on from the list: the editor once it has explanations, the problem check before
 * that. A reload or a shared link keeps the step the address names instead (`&step=`, UC-I02). */
export function reopenStage(worksheet: Pick<Worksheet, "problems">): Stage {
  return worksheet.problems.some((problem) => problem.solution) ? "document" : "problems";
}

/** Where the teacher is inside the open worksheet: the step, and what is open on it. */
export function useWorkspaceView() {
  const [stage, setStage] = useState<Stage>("problems");
  const [grid, setGrid] = useState(false);
  const [preview, setPreview] = useState(false);
  const [history, setHistory] = useState(false);
  return { stage, setStage, grid, setGrid, preview, setPreview, history, setHistory };
}

export type WorkspaceView = ReturnType<typeof useWorkspaceView>;

type Outside = {
  readonly doc: WorksheetDocument;
  readonly jobs: WorksheetJobs;
  readonly view: WorkspaceView;
  readonly worksheets: WorksheetSummary[];
  readonly setError: (message: string | null) => void;
};

/** Moving between worksheets: opening one, starting one (empty, typed, or from a file), replacing its source,
 * going back to an earlier version, and deleting it. */
export function useWorksheetNavigation({ doc, jobs, view, worksheets, setError }: Outside) {
  const { worksheet, savedWorksheet, dirty, activeId, run, persist, refreshList, setSavedWorksheet, setWorksheet, setDirty, setSelectedId } = doc;
  const { setJob, setJobId, setMissed } = jobs;
  const { setStage, setGrid, setPreview, setHistory } = view;

  /** Puts a worksheet fetched from the server on screen as the saved, clean state and drops anything from the last one. */
  const show = (next: Worksheet | null, options: { stage?: Stage; selectFirst?: boolean } = {}) => {
    activeId.current = next?.id ?? null;
    setSavedWorksheet(next); setWorksheet(next); setDirty(false);
    setSelectedId(options.selectFirst === false ? null : next?.problems[0]?.id ?? null);
    setJob(null); setJobId(null); setMissed({}); setPreview(false); setHistory(false); setStage(options.stage ?? "problems");
  };
  const open = async (id: string, at?: Stage): Promise<void> => {
    if (dirty) { setError(SAVE_PROMPT.beforeLeaving); return; }
    await run("작업 여는 중", async () => {
      const next = await getWorksheet(id);
      // A worksheet reopens where the work is: the step its address names, else the editor once it has
      // explanations, the problem check before that.
      show(next, { stage: at ?? reopenStage(next) });
      if (next.jobId) {
        // Only a job still under way is shown again; a finished one's result is already in the worksheet.
        const current = await getJob(next.jobId);
        if (current.state === "queued" || current.state === "running") { setJob(current); setJobId(current.id); }
        // A running generation's failures so far show at once too, before its next update arrives.
        if (current.kind === "generate") setMissed(missedById(current));
      }
    });
  };
  /** 새 해설지 만들기 closes the open worksheet onto the start choices (파일 선택, 직접 입력, 예제). The worksheet is made
      when the teacher picks one, so leaving the choices leaves no empty worksheet in 내 해설지 (QA 2026-11-08).
      Returns whether the start view is showing. */
  const start = () => {
    if (dirty) { setError(SAVE_PROMPT.beforeStarting); return false; }
    setError(null);
    show(null);
    return true;
  };
  /** 문제를 직접 입력할게요 on the empty workspace: the new worksheet opens on one empty problem, ready to type, rather
      than on a second upload well that offers the same choice again (UC-B07). */
  const startManual = () => {
    if (dirty) { setError(SAVE_PROMPT.beforeStarting); return; }
    void run("새 작업 만드는 중", async () => {
      const created = await createWorksheet(newTitle(worksheets));
      show(created, { selectFirst: false });
      const first = newProblem(0);
      setWorksheet({ ...created, problems: [first] }); setDirty(true);
      setSelectedId(first.id); setGrid(false);
      await refreshList();
    });
  };
  const sendSource = async (target: Worksheet, file: File) => {
    const next = await uploadSource(target.id, file);
    setSavedWorksheet(next); setWorksheet(next); setSelectedId(next.problems[0]?.id ?? null); setDirty(false); setGrid(true);
    await refreshList();
    // A text PDF already has its problems; its figures are found in the background and attached to them.
    if (next.source?.kind === "pdf" && next.problems.some((problem) => problem.crop && problem.text.trim())) {
      const result = await detectFigures(next);
      setJob(await getJob(result.jobId));
      setJobId(result.jobId);
    }
  };
  const upload = (file: File) => {
    if (!worksheet) return;
    const problem = fileProblem(file);
    if (problem) { setError(problem); return; }
    const current = worksheet;
    void run(UPLOAD_LABEL, async () => { await sendSource(await persist(current), file); });
  };
  /** The empty workspace takes a file directly: one choice makes the worksheet and reads the file. */
  const startWithFile = (file: File, name?: string) => {
    if (dirty) { setError(SAVE_PROMPT.beforeStarting); return; }
    const problem = fileProblem(file);
    if (problem) { setError(problem); return; }
    void run(UPLOAD_LABEL, async () => {
      const created = await createWorksheet(newTitle(worksheets, name));
      show(created, { selectFirst: false });
      try {
        await sendSource(created, file);
      } catch (cause) {
        // A file the server refuses must not leave an empty worksheet behind in 내 해설지 (UC-B04).
        if (cause instanceof ApiError) {
          await deleteWorksheet(created.id).catch(() => undefined);
          show(null);
          await refreshList().catch(() => undefined);
        }
        throw cause;
      }
    });
  };
  const restore = (fromRevision: number) => {
    const current = savedWorksheet ?? worksheet;
    if (!current) return;
    void run("판본 되돌리는 중", async () => {
      const restored = await restoreWorksheet(current, fromRevision);
      setSavedWorksheet(restored);
      setWorksheet(restored);
      setDirty(false);
      await refreshList();
      setHistory(false);
    });
  };
  /** Deleting drops unsaved edits with the worksheet; the confirmation names them, so no save is forced first. */
  const removeWorksheet = () => {
    if (!worksheet) return;
    const targetId = worksheet.id;
    void run("해설지 삭제 중", async () => {
      await deleteWorksheet(targetId);
      show(null);
      await refreshList();
    });
  };
  return { open, start, startManual, startWithFile, upload, restore, removeWorksheet };
}
