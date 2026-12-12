import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { diagramSchema } from "./harness-contracts";
import type { Diagram, DocBlock, Problem } from "./harness-contracts";
import type * as Client from "./client";
import { SolutionEditor } from "./document";
import { diagramAlt, diagramCaption, readableFormula } from "./doc-blocks";

// The editor draws each scene through the server; the caption and the delete flow do not need the image itself.
vi.mock("./client", async (importOriginal) => ({
  ...await importOriginal<typeof Client>(),
  renderDiagram: vi.fn(() => new Promise(() => {})),
}));

const STAGES = [{ stepId: "", caption: "주어진 삼각형" }, { stepId: "s1", caption: "변을 그린다" },
  { stepId: "s2", caption: "" }];

function scene(frame: number): Diagram {
  return {
    schemaVersion: "3", kind: "scene", caption: "코사인법칙을 쓰는 삼각형", axes: false, axisNames: [], stages: STAGES,
    frame,
    points: [{ name: "A", x: "0", y: "0", aux: false, showCoordinates: false, named: true, open: false, hidden: false,
      stage: 0 },
    { name: "B", x: "8", y: "0", aux: false, showCoordinates: false, named: true, open: false, hidden: false,
      stage: 0 }],
    segments: [], polygons: [], circles: [], curves: [], conics: [], regions: [], marks: [], aux: [],
  } as Diagram;
}

function stagedDocument(): DocBlock[] {
  return [
    { id: "s1", kind: "step", heading: "변을 그린다", body: "", latex: null },
    { id: "s2", kind: "step", heading: "수선을 내린다", body: "", latex: null },
    { id: "figure-scene", kind: "figure", diagram: scene(0) },
    { id: "figure-scene-1", kind: "figure", stepRef: "s1", diagram: scene(1) },
    { id: "figure-scene-2", kind: "figure", stepRef: "s2", diagram: scene(2) },
  ] as DocBlock[];
}

function problem(): Problem {
  return {
    id: "p1", number: "1", text: "삼각형", confirmed: true, needsFigure: false, figureNote: "",
    figureFacts: [], figureFactsConfirmed: false, figureCaptions: {}, figureLayout: {}, blocks: [], assets: [],
    memo: "", depth: "auto", graphChoice: null,
    solution: {
      title: "코사인법칙", summary: "", finalAnswer: "7", status: "draft", checks: [],
      steps: [{ id: "s1", heading: "변을 그린다", body: "", latex: null },
        { id: "s2", heading: "수선을 내린다", body: "", latex: null }],
      document: stagedDocument(), acknowledgedChecks: [], proofReview: [], model: null,
      contractStatus: "legacy_unverified",
    },
  } as unknown as Problem;
}

let root: Root;
let container: HTMLDivElement;
const onChange = vi.fn();

beforeEach(async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => root.render(createElement(SolutionEditor, {
    problem: problem(), onChange, disabled: false, mustSave: false, assist: null,
  })));
  await act(async () => { await Promise.resolve(); });
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function graph(): Diagram {
  return {
    schemaVersion: "1", kind: "function_graph",
    functions: [{ expr: "x^2-4*x+3", var: "x", start: "-1", end: "5", label: "y=x^2-4*x+3" }],
    points: [], xLabel: "x", yLabel: "y",
  } as Diagram;
}

describe("단계 그림", () => {
  it("단계 그림 alt는 같은 장면이라도 그 단계를 말하고, 함수 그래프 alt는 읽을 수 있는 수식이다", () => {
    expect(diagramAlt(scene(0))).toBe("코사인법칙을 쓰는 삼각형, 주어진 삼각형");
    expect(diagramAlt(scene(1))).toBe("코사인법칙을 쓰는 삼각형, 변을 그린다");
    expect(diagramAlt(scene(2))).toBe("코사인법칙을 쓰는 삼각형, 2단계 그림");
    expect(diagramAlt(graph())).toBe("y=x²-4x+3의 그래프");
    expect(readableFormula("sqrt(3)*x^2")).toBe("√3x²");
  });

  it("각 단계 그림은 그 단계가 더하는 것을 캡션으로 말한다", () => {
    expect(diagramCaption(scene(1))).toBe("변을 그린다");
    expect(diagramCaption(scene(2))).toBe("2단계 그림");
    expect(diagramCaption(scene(0))).toBe("");
    const captions = [...container.querySelectorAll(".stage-caption")].map((node) => node.textContent);
    expect(captions).toEqual(["변을 그린다", "2단계 그림"]);
  });

  it("블록 편집을 열면 첫 칸으로, 닫으면 고치기 버튼으로 포커스가 돌아온다", async () => {
    const edit = container.querySelector<HTMLButtonElement>('[data-block-id="s1"] .block-toolbar button');
    expect(edit?.getAttribute("aria-label")).toBe("풀이 1 고치기");
    await act(async () => edit?.click());
    expect(document.activeElement).toBe(container.querySelector('[data-block-id="s1"] input'));
    const cancel = [...container.querySelectorAll("button")].find((button) => button.textContent === "취소");
    await act(async () => cancel?.click());
    expect(document.activeElement?.getAttribute("aria-label")).toBe("풀이 1 고치기");
  });

  it("단계를 지우면 그 자리에 온 블록의 도구로 포커스가 간다", async () => {
    const remove = container.querySelector<HTMLButtonElement>('[data-block-id="s1"] [aria-label="풀이 1 삭제"]');
    await act(async () => remove?.click());
    const confirm = [...(container.querySelector("dialog")?.querySelectorAll("button") ?? [])].find((button) => button.textContent === "이 단계 삭제");
    await act(async () => confirm?.click());
    expect(onChange).toHaveBeenCalled();
    expect(document.activeElement?.closest("[data-block-id]")?.getAttribute("data-block-id")).toBe("s2");
  });

  it("한 단계 그림을 지우면 같은 장면의 단계 그림을 모두 지운다", async () => {
    const remove = [...container.querySelectorAll("button")].find((button) => button.textContent === "그림 삭제");
    expect(remove).toBeTruthy();
    await act(async () => (remove as HTMLButtonElement).click());
    const dialog = container.querySelector("dialog");
    expect(dialog).toBeTruthy();
    const confirm = [...(dialog?.querySelectorAll("button") ?? [])].find((button) => button.textContent === "그림 삭제");
    await act(async () => (confirm as HTMLButtonElement).click());
    expect(onChange).toHaveBeenCalled();
    const next = onChange.mock.calls.at(-1)?.[0] as Problem;
    expect(next.solution?.document?.filter((block) => block.kind === "figure")).toEqual([]);
    expect(next.solution?.document?.map((block) => block.id)).toEqual(["s1", "s2"]);
  });
});

describe("이차곡선 그림", () => {
  it("저장한 해설지를 다시 읽어도 이차곡선 요소가 빠지지 않는다", () => {
    const scene = { kind: "scene", axes: true, points: [{ name: "F", x: "5", y: "0" }],
      conics: [{ kind: "hyperbola", a: "3", b: "4", asymptotes: true }] };
    const parsed = diagramSchema.parse(scene);
    expect(parsed.kind === "scene" && parsed.conics).toEqual([{ kind: "hyperbola", h: "0", k: "0", a: "3", b: "4",
      p: "1", axis: "x", reach: "", asymptotes: true, directrix: false, aux: false, stage: 0 }]);
  });
});
