import { useEffect, useRef } from "react";
import type { RefObject } from "react";

type View = {
  path: string;
  worksheetId: string | null;
  stage: string;
  preview: boolean;
  grid: boolean;
  selectedId: string | null;
};

/** Brings the top of the open problem's detail into view when it sits above the sticky header and toolbar. */
function revealDetail(column: HTMLElement | null) {
  const detail = column?.querySelector<HTMLElement>(".list-detail");
  if (!column || !detail) return;
  const header = column.querySelector<HTMLElement>(".workspace-topbar")?.offsetHeight ?? 0;
  const toolbar = column.querySelector<HTMLElement>(".document-toolbar");
  const toolbarHeight = toolbar && getComputedStyle(toolbar).position === "sticky" ? toolbar.offsetHeight : 0;
  const gap = detail.getBoundingClientRect().top - column.getBoundingClientRect().top - header - toolbarHeight - 16;
  if (gap < 0) column.scrollBy({ top: gap });
}

/** Where the main column stands and what has the keyboard after a change of page, worksheet, step, view or problem. */
export function useWorkspaceScroll(main: RefObject<HTMLElement>, { path, worksheetId, stage, preview, grid, selectedId }: View) {
  // A new page, worksheet, step or view starts at its top; the scroll offset of the last one means nothing here.
  // biome-ignore lint/correctness/useExhaustiveDependencies: these values are the triggers, not inputs.
  useEffect(() => { main.current?.scrollTo({ top: 0 }); }, [path, worksheetId, stage, preview, grid]);
  // Picking another problem from the sticky rail brings that problem's top into view if it was scrolled past.
  // biome-ignore lint/correctness/useExhaustiveDependencies: the selection is the trigger.
  useEffect(() => { revealDetail(main.current); }, [selectedId]);
  // Moving between 문항 확인 / 해설지 양식 / 해설 편집 keeps the keyboard user in the new step, at its heading.
  const lastStage = useRef<{ worksheetId: string | null; stage: string }>({ worksheetId: null, stage: "" });
  // biome-ignore lint/correctness/useExhaustiveDependencies: the stage change is the trigger; the heading is looked up then.
  useEffect(() => {
    const previous = lastStage.current;
    lastStage.current = { worksheetId, stage };
    if (previous.worksheetId !== worksheetId || previous.stage === stage) return;
    const heading = main.current?.querySelector<HTMLElement>(".workspace-body h2[tabindex='-1']");
    // 해설 편집 names itself only for assistive tech (its heading is sr-only), so the focus ring would be invisible
    // there; the selected problem in the rail is the visible place the work continues from.
    const target = heading?.classList.contains("sr-only")
      ? main.current?.querySelector<HTMLElement>(".workspace-body .problem-item[aria-current='true']") ?? heading
      : heading;
    target?.focus({ preventScroll: true });
  }, [worksheetId, stage]);
}
