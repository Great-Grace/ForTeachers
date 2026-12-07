// A draft made from figure facts the teacher has not confirmed: the screen says so before the job (frame stage),
// on the draft (document stage), and approval and export wait for the confirmation (FIGURE_PROBLEMS_SPEC §7).
import { act, createElement, createRef, useState } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { canExport, changeProblem, newProblem, solutionSchema } from "./client";
import type { Problem, Solution, Worksheet } from "./client";
import { WorksheetView } from "./WorksheetView";
import type { Stage } from "./WorksheetView";

let root: Root;
let container: HTMLDivElement;
let latest: Worksheet;
const onStage = vi.fn<(stage: Stage) => void>();
const onSelect = vi.fn<(id: string | null) => void>();

const made: Solution = {
  title: "피타고라스 정리로 풀기", summary: "빗변", steps: [{ id: "s1", heading: "빗변을 구한다", body: "두 변으로 빗변을 구한다.", latex: "x=13" }],
  finalAnswer: "13", checks: [{ id: "c1", status: "pass", message: "검산했어요." }], acknowledgedChecks: [], status: "draft", model: null,
  contractStatus: "legacy_unverified", document: [],
};

function problem(n: number, patch: Partial<Problem>): Problem {
  return { ...newProblem(n - 1), id: `p${n}`, number: String(n), text: `${n}번 문제`, confirmed: true, figureCaptions: {}, ...patch };
}

function sheet(problems: Problem[]): Worksheet {
  return { id: "w1", title: "해설지", revision: 1, frame: "standard", audience: "h1s1", source: null, problems, updatedAt: "2026-11-08T00:00:00Z", jobId: null };
}

function Harness({ stage, initial, selectedId }: { stage: Stage; initial: Worksheet; selectedId: string | null }) {
  const [worksheet, setWorksheet] = useState(initial);
  latest = worksheet;
  const noop = () => undefined;
  return createElement(WorksheetView, {
    stage, worksheet, savedWorksheet: worksheet, selected: worksheet.problems.find((p) => p.id === selectedId) ?? null,
    locked: false, editLocked: false, generating: false, missed: {}, dirty: false, grid: false, preview: false, edition: "teacher",
    capabilities: { generation: true, extraction: true, reason: null }, fileInput: createRef<HTMLInputElement>(),
    onSelect, onGrid: noop, onPreview: noop, onEditionChange: noop, onStage, onChange: setWorksheet,
    onProblemChange: (next) => setWorksheet((w) => ({ ...w, problems: w.problems.map((p) => p.id === next.id ? next : p) })),
    onMove: noop, onUpload: noop, onGenerate: noop, onTranscribe: noop, onExport: noop,
    history: false, onHistory: noop, onRestore: noop, onRequestRevision: async () => { throw new Error("unused"); },
  });
}

async function show(stage: Stage, initial: Worksheet, selectedId: string | null = null) {
  await act(async () => root.render(createElement(Harness, { stage, initial, selectedId })));
}

function button(text: string): HTMLButtonElement {
  const found = [...container.querySelectorAll("button")].find((b) => b.textContent?.includes(text));
  if (!found) throw new Error(`Missing button: ${text}`);
  return found;
}

function checkbox(text: string): HTMLInputElement {
  const found = [...container.querySelectorAll("label")].find((l) => l.textContent?.includes(text))?.querySelector<HTMLInputElement>("input[type=checkbox]");
  if (!found) throw new Error(`Missing checkbox: ${text}`);
  return found;
}

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  onStage.mockReset();
  onSelect.mockReset();
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

describe("그림 조건이 확인되지 않은 해설", () => {
  it("해설 계약은 unconfirmedFigureFacts를 기본 false로 읽는다", () => {
    expect(solutionSchema.parse({ ...made, document: undefined }).unconfirmedFigureFacts).toBeFalsy();
    expect(solutionSchema.parse({ ...made, unconfirmedFigureFacts: true }).unconfirmedFigureFacts).toBe(true);
  });

  it("표시가 붙은 해설은 승인되어 있어도 내보낼 수 없다", () => {
    const approved = { ...made, status: "approved" as const };
    expect(canExport(sheet([problem(1, { solution: approved })]))).toBe(true);
    expect(canExport(sheet([problem(1, { solution: { ...approved, unconfirmedFigureFacts: true } })]))).toBe(false);
  });

  it("양식 화면은 그림 조건이 없는 문항과 아직 확인하지 않은 문항을 따로 알린다", async () => {
    await show("frame", sheet([
      problem(1, {}),
      problem(2, { needsFigure: true, figureFacts: [] }),
      problem(3, { needsFigure: true, figureFacts: ["$AB=13$"] }),
    ]));
    const text = container.textContent ?? "";
    // Without any condition the problem cannot be made; with unconfirmed ones it is made but cannot be approved yet
    expect(text).toContain("그림 조건이 없는 문항이 있어요");
    expect(text).toContain("2번은 그림 조건을 적고 확인하거나");
    expect(text).toContain("그림에서 읽은 조건을 아직 확인하지 않은 문항이 있어요");
    expect(text).toContain("3번은 해설을 만들지만");
    expect(text).not.toContain("이번 제작에서 빠져요");
    // Each notice leads to the first problem it names
    await act(async () => button("그림 조건 적기").click());
    expect(onSelect).toHaveBeenLastCalledWith("p2");
    expect(onStage).toHaveBeenLastCalledWith("problems");
    await act(async () => button("그림 조건 확인으로").click());
    expect(onSelect).toHaveBeenLastCalledWith("p3");
  });

  it("표시가 붙은 초안은 안내가 보이고 승인 버튼이 잠기며, 안내의 버튼이 문항 확인으로 보낸다", async () => {
    const marked = problem(1, { needsFigure: true, figureFacts: ["$AB=13$"], solution: { ...made, unconfirmedFigureFacts: true } });
    await show("document", sheet([marked]), "p1");
    expect(container.textContent).toContain("그림에서 읽은 조건을 확인해야 승인할 수 있어요");
    const approve = container.querySelector<HTMLButtonElement>("button.review-approve");
    expect(approve?.disabled).toBe(true);
    await act(async () => button("그림 조건 확인으로").click());
    expect(onSelect).toHaveBeenLastCalledWith("p1");
    expect(onStage).toHaveBeenLastCalledWith("problems");
    expect(latest.problems[0].solution?.status).toBe("draft");
  });

  it("'그림 없이 풀 수 있어요'를 바꾸면 그림 조건으로 만든 초안을 지운다(서버 generation_input과 같은 규칙)", async () => {
    // Review S1: the draft (made from the unconfirmed facts) stayed and lost its mark, so it could be approved and exported
    const marked = problem(1, { needsFigure: true, figureFacts: ["$AB=13$"], solution: { ...made, unconfirmedFigureFacts: true } });
    expect(changeProblem(marked, { needsFigure: false }).solution).toBeNull();
    expect(changeProblem({ ...marked, needsFigure: false }, { needsFigure: true }).solution).toBeNull();
    expect(changeProblem(marked, { needsFigure: true }).solution).toEqual(marked.solution);
    // On the screen: unlock the frozen fields, then tick it
    await show("problems", sheet([marked]), "p1");
    await act(async () => button("문항 고치기").click());
    await act(async () => button("해설 지우고 고치기").click());
    await act(async () => checkbox("그림 없이 풀 수 있어요").click());
    expect(latest.problems[0].needsFigure).toBe(false);
    expect(latest.problems[0].solution).toBeNull();
  });

  it("승인한 문항에서 그림 확인을 풀면 저장이 막히지 않고 초안으로 돌아가 표시가 붙는다", async () => {
    // Review S3: unticking left the solution approved and the save failed with 422 figure_unconfirmed
    const approved = problem(1, { needsFigure: true, figureFacts: ["$AB=13$"], figureFactsConfirmed: true, solution: { ...made, status: "approved" } });
    await show("problems", sheet([approved]), "p1");
    await act(async () => checkbox("그림과 비교했고, 조건이 맞아요").click());
    expect(latest.problems[0].figureFactsConfirmed).toBe(false);
    expect(latest.problems[0].solution?.status).toBe("draft");
    expect(latest.problems[0].solution?.unconfirmedFigureFacts).toBe(true);
    expect(canExport(latest)).toBe(false);
    // Confirming again keeps the draft and drops the mark; the approval is the teacher's next step, not automatic
    await act(async () => checkbox("그림과 비교했고, 조건이 맞아요").click());
    expect(latest.problems[0].solution?.status).toBe("draft");
    expect(latest.problems[0].solution?.unconfirmedFigureFacts).toBe(false);
  });

  it("표시가 없는 초안은 안내 없이 승인할 수 있다", async () => {
    await show("document", sheet([problem(1, { needsFigure: true, figureFacts: ["$AB=13$"], figureFactsConfirmed: true, solution: made })]), "p1");
    expect(container.textContent).not.toContain("그림에서 읽은 조건을 확인해야 승인할 수 있어요");
    expect(container.querySelector<HTMLButtonElement>("button.review-approve")?.disabled).toBe(false);
  });
});
