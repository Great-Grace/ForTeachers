import { useRef, useState } from "react";
import { ApiError, getWorksheet, getWorksheets, keepNumberRun, reviseBlock, saveWorksheet } from "./client";
import type { BlockProposal, Problem, Worksheet, WorksheetSummary } from "./client";
import type { WorksheetConflict } from "./ConflictRecovery";

/** Structural equality, so an edit that is typed and then taken back (취소, retyping the old text) is not "unsaved". */
function same(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (typeof a !== "object" || typeof b !== "object" || a === null || b === null) return false;
  if (Array.isArray(a) !== Array.isArray(b)) return false;
  const left = a as Record<string, unknown>;
  const right = b as Record<string, unknown>;
  const keys = Object.keys(left);
  return keys.length === Object.keys(right).length && keys.every((key) => same(left[key], right[key]));
}

type Outside = {
  readonly setError: (message: string | null) => void;
  readonly setWorksheets: (worksheets: WorksheetSummary[]) => void;
};

/** The open worksheet as edited and as last saved, the requests that save it, and what a failed save leaves on
 * screen (the busy label, a revision conflict). */
export function useWorksheetDocument({ setError, setWorksheets }: Outside) {
  const [worksheet, setWorksheet] = useState<Worksheet | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const activeId = useRef<string | null>(null);
  const [savedWorksheet, setSavedWorksheet] = useState<Worksheet | null>(null);
  const [conflict, setConflict] = useState<WorksheetConflict | null>(null);
  const dirtyRef = useRef(false);
  dirtyRef.current = dirty;
  /** Shows a failed request as the workspace notice. */
  const report = (cause: ApiError) => setError(cause.message);

  const selected = worksheet?.problems.find((item) => item.id === selectedId) ?? worksheet?.problems[0] ?? null;
  // Dirty means "differs from the saved worksheet", not "was touched": cancelling a block edit clears it again.
  const apply = (next: Worksheet) => { setWorksheet(next); setDirty(!same(next, savedWorksheet)); };
  /** Runs one request with the header's busy label; resolves true when the action completed, false when it failed
      with an error the screen now shows (a notice, or the conflict panel). */
  const run = async (label: string, action: () => Promise<void>): Promise<boolean> => {
    setBusy(label); setError(null);
    try { await action(); return true; }
    catch (cause) {
      if (cause instanceof ApiError) {
        if (cause.code === "revision_conflict" && worksheet) {
          setConflict({ local: worksheet, latest: null });  // the conflict panel explains it; no second notice
        } else report(cause);
        return false;
      }
      throw cause;
    }
    finally { setBusy(null); }
  };
  const refreshList = async () => setWorksheets((await getWorksheets()).worksheets);
  /** A worksheet as the server has it becomes both the saved and the edited copy, with nothing unsaved. */
  const showSaved = (next: Worksheet | null) => { setSavedWorksheet(next); setWorksheet(next); setDirty(false); };
  const persist = async (current: Worksheet, changed = dirty): Promise<Worksheet> => {
    const saved = changed ? await saveWorksheet(current) : current;
    showSaved(saved); await refreshList(); return saved;
  };
  const compareConflict = () => {
    if (!conflict) return;
    const local = conflict.local;
    void run("최신 저장본 확인 중", async () => {
      const latest = await getWorksheet(local.id);
      setConflict({ local, latest });
    });
  };
  /** Leaves the conflict unresolved: the edits stay on screen, unsaved, and the next save raises it again. */
  const dismissConflict = () => { setConflict(null); setError(null); };
  /** Takes one side of a compared conflict; false when there is nothing compared to take. */
  const resolveConflict = (useLocal: boolean): boolean => {
    if (!conflict?.latest) return false;
    const { local, latest } = conflict;
    setSavedWorksheet(latest);
    setWorksheet(useLocal ? { ...latest, title: local.title, frame: local.frame, audience: local.audience, problems: local.problems } : latest);
    setDirty(useLocal); setConflict(null); setError(null);
    return true;
  };
  const updateProblem = (problem: Problem) => {
    if (worksheet) apply({ ...worksheet, problems: worksheet.problems.map((item) => item.id === problem.id ? problem : item) });
  };
  const moveProblem = (direction: -1 | 1) => {
    if (!worksheet || !selected) return;
    const index = worksheet.problems.findIndex((item) => item.id === selected.id);
    const destination = index + direction;
    if (destination < 0 || destination >= worksheet.problems.length) return;
    const problems = [...worksheet.problems];
    problems.splice(index, 1); problems.splice(destination, 0, selected);
    apply({ ...worksheet, problems: keepNumberRun(worksheet.problems, problems) });
  };
  const requestRevision = async (problemId: string, blockId: string, instruction: string): Promise<BlockProposal> => {
    const current = savedWorksheet ?? worksheet;
    if (!current) throw new Error("작업 중인 해설지가 없어요.");
    return reviseBlock(current, problemId, blockId, instruction);
  };
  /** Applies a title from the header and saves it, with any other unsaved edits, through the usual save. */
  const rename = (title: string) => {
    if (!worksheet) return;
    const next = { ...worksheet, title };
    apply(next);
    void run("저장 중", async () => { await persist(next, true); });
  };
  return {
    worksheet, setWorksheet, savedWorksheet, setSavedWorksheet, selected, selectedId, setSelectedId, dirty, setDirty,
    dirtyRef, activeId, busy, conflict,
    report, apply, run, refreshList, showSaved, persist, compareConflict, dismissConflict, resolveConflict,
    updateProblem, moveProblem, requestRevision, rename,
  };
}

export type WorksheetDocument = ReturnType<typeof useWorksheetDocument>;
