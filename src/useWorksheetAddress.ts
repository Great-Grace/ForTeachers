import { useEffect, useRef, useState } from "react";
import type { WorksheetSummary } from "./client";
import type { Stage } from "./worksheet-stage";
import { ACCOUNT, normalizePath, STYLE, WORKSPACE } from "./router";

const STAGES: readonly Stage[] = ["problems", "frame", "document"];

type Input = {
  path: string;
  initializing: boolean;
  /** The worksheet list has been read, so an empty list means the teacher has none. */
  listed: boolean;
  worksheets: WorksheetSummary[];
  error: string | null;
  worksheetId: string | null;
  /** The open step when it is not the one the worksheet would open on anyway; it goes into the address. */
  step: Stage | null;
  worksheetTitle: string | null;
  open: (id: string, step?: Stage) => Promise<void>;
  /** A `?worksheet=` link names a worksheet that is not in the list. */
  onMissing?: () => void;
};

/** Keeps the open worksheet and the browser address in step: the tab title names it, a `?worksheet=` link reopens
 * it (on the step `&step=` names) once after the list loads, and the address follows the open worksheet afterwards.
 * Returns whether a linked worksheet is still on its way. */
export function useWorksheetAddress({ path, initializing, listed, worksheets, error, worksheetId, step, worksheetTitle, open, onMissing }: Input) {
  // The tab title names the open worksheet, so a teacher with several tabs can tell them apart (Vercel guidelines).
  useEffect(() => {
    document.title = path === ACCOUNT ? "내 데이터 - ForTeachers" : path === STYLE ? "내 해설 스타일 - ForTeachers"
      : worksheetTitle ? `${worksheetTitle} - ForTeachers` : "ForTeachers";
  }, [path, worksheetTitle]);
  // The open worksheet lives in the address (?worksheet=<id>), so a reload or a shared link reopens it instead of
  // dropping the teacher on the empty workspace. The address is replaced, not pushed: no history entry per click.
  const restored = useRef(false);
  // Reloading a `?worksheet=` link: the worksheet is on its way, so the empty workspace must not paint first (R8).
  const [restoring, setRestoring] = useState(() => new URLSearchParams(window.location.search).has("worksheet"));
  // biome-ignore lint/correctness/useExhaustiveDependencies: runs once, after the list loads.
  useEffect(() => {
    if (initializing || restored.current) return;
    const query = new URLSearchParams(window.location.search);
    const wanted = query.get("worksheet");
    // The list may not have arrived yet; wait for it rather than dropping the link. A failed
    // list means the link cannot be resolved, so the loading state gives way to the error notice. Once read, an
    // empty list is an answer: the teacher has no worksheets, so the link is dead (UC-I07).
    if (wanted && !listed) { if (error) setRestoring(false); return; }
    restored.current = true;
    if (!wanted) { setRestoring(false); return; }
    // The step the address names (UC-I02: a reload on 해설지 양식 stays there); anything else is ignored.
    const named = STAGES.find((item) => item === query.get("step"));
    if (worksheets.some((item) => item.id === wanted)) void open(wanted, named).finally(() => setRestoring(false));
    else { setRestoring(false); window.history.replaceState(null, "", WORKSPACE); onMissing?.(); }
  }, [initializing, listed, worksheets.length]);
  useEffect(() => {
    if (!restored.current || path !== WORKSPACE) return;
    const address = worksheetId
      ? `${WORKSPACE}?worksheet=${encodeURIComponent(worksheetId)}${step ? `&step=${step}` : ""}` : WORKSPACE;
    const sync = () => {
      // The listener outlives this render; read the route from the address so a move to 내 데이터 is left alone.
      if (normalizePath(window.location.pathname) !== WORKSPACE) return;
      if (`${window.location.pathname}${window.location.search}` !== address) window.history.replaceState(null, "", address);
    };
    sync();
    // Back/forward can rewrite the address under the open screen; the screen is the source of truth, so it writes
    // its worksheet back into the address instead of leaving a reload to open the empty workspace.
    window.addEventListener("popstate", sync);
    return () => window.removeEventListener("popstate", sync);
  }, [path, worksheetId, step]);

  return restoring;
}
