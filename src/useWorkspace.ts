import { useEffect, useRef, useState } from "react";
import { canExport } from "./client";
import type { ExportFormat } from "./client";
import type { Edition } from "./doc-blocks";
import { useSession } from "./useSession";
import { useWorksheetDocument } from "./useWorksheetDocument";
import { useWorksheetJobs } from "./useWorksheetJobs";
import { useWorksheetNavigation, useWorkspaceView } from "./useWorksheetNavigation";
import { downloadWorksheet } from "./worksheetFiles";

export { UPLOAD_LABEL } from "./worksheet-stage";
export { SAVE_PROMPTS } from "./workspace-messages";
export { reopenStage } from "./useWorksheetNavigation";

/** Everything the workspace screen reads and does, composed from the server's capabilities, the open worksheet's document, its
 * server job and the moves between worksheets. */
export function useWorkspace() {
  const [error, setError] = useState<string | null>(null);
  const { session, initializing, setBoot, worksheets, setWorksheets, listed } = useSession(setError);
  const view = useWorkspaceView();
  const fileInput = useRef<HTMLInputElement>(null);
  const [toast, setToast] = useState<string | null>(null);
  const doc = useWorksheetDocument({ setError, setWorksheets });
  const jobs = useWorksheetJobs({
    doc, setError, setWorksheets,
    onGenerating: () => { view.setStage("document"); view.setPreview(false); },
  });
  const navigation = useWorksheetNavigation({ doc, jobs, view, worksheets, setError });
  const { worksheet, dirty } = doc;

  // Unsaved edits (an approval is one) would vanish on reload or tab close; the browser asks first.
  useEffect(() => {
    if (!dirty) return;
    const guard = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", guard);
    return () => window.removeEventListener("beforeunload", guard);
  }, [dirty]);

  const editLocked = doc.busy !== null || jobs.loadingResult || doc.conflict !== null;  // drafts stay editable while others are made
  const locked = editLocked || jobs.generating;
  const resolveConflict = (useLocal: boolean) => {
    if (doc.resolveConflict(useLocal)) { jobs.setJob(null); jobs.setJobId(null); }
  };
  const exportFile = async (format: "markdown" | ExportFormat, edition: Edition = "teacher") => {
    if (!worksheet) return;
    const unsaved = dirty;
    const saved = await doc.persist(worksheet);
    if (!canExport(saved)) { setError("승인한 문항이 없어요. 해설을 확인하고 승인하거나, 해설이 없는 문항은 다시 만들거나 직접 써서 승인한 뒤 내보낼 수 있어요."); return; }
    const done = await downloadWorksheet(saved, format, edition);
    // Exporting saves the edits first; the teacher is told, since the save changes 판본 기록 too (UC-H04).
    setToast(unsaved ? `수정 내용을 저장하고 ${done}` : done);
  };
  return {
    session, initializing, listed, setBoot, worksheets, worksheet, savedWorksheet: doc.savedWorksheet, selected: doc.selected,
    stage: view.stage, setStage: view.setStage, grid: view.grid, setGrid: view.setGrid, preview: view.preview, setPreview: view.setPreview,
    busy: doc.busy, dirty, error, setError, job: jobs.job, jobId: jobs.jobId, fileInput, conflict: doc.conflict, locked, editLocked,
    generating: jobs.generating, missed: jobs.missed, reconnecting: jobs.reconnecting,
    history: view.history, setHistory: view.setHistory, restore: navigation.restore, toast, setToast,
    apply: doc.apply, run: doc.run, persist: doc.persist, compareConflict: doc.compareConflict, resolveConflict, dismissConflict: doc.dismissConflict,
    open: navigation.open, start: navigation.start, startManual: navigation.startManual, startWithFile: navigation.startWithFile,
    updateProblem: doc.updateProblem, moveProblem: doc.moveProblem, upload: navigation.upload,
    generate: jobs.generate, transcribe: jobs.transcribe, cancelJob: jobs.cancelJob, exportFile, setSelectedId: doc.setSelectedId,
    requestRevision: doc.requestRevision, removeWorksheet: navigation.removeWorksheet, rename: doc.rename,
  };
}
