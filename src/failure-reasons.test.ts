import { act, createElement, createRef, useEffect } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { newProblem, problemLabel } from "./client";
import type { Job, Worksheet } from "./client";
import { JobProgress } from "./ui";
import { WorksheetView } from "./WorksheetView";
import { ReviewPanel } from "./SolutionReview";
import { useJobWatch } from "./useJobWatch";
import { diffWorksheets } from "./version-diff";
import type { Missed } from "./useJobWatch";

let root: Root;
let container: HTMLDivElement;

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const SOURCE_MESSAGE = "문항 글에 다른 문항이나 안내 문구가 섞여 있는 것 같아요. 이 문항의 글만 남기고 다시 만들어 주세요.";
const failed: Job["missed"][number] = { problemId: "m24", reason: "failed", cause: "source", message: SOURCE_MESSAGE };

/** 공통 1번과 선택과목 미적분 24번: 24번은 문항 글을 읽지 못해 실패했다. */
function sheet(): Worksheet {
  return {
    id: "worksheet-1", title: "해설지", revision: 1, frame: "standard", audience: "h3", source: null,
    problems: [
      { ...newProblem(0), id: "p1", number: "1", text: "x=1", confirmed: true, figureCaptions: {} },
      { ...newProblem(1), id: "m24", number: "24", subject: "미적분", text: "x=24", confirmed: true, figureCaptions: {} },
    ],
    updatedAt: "2026-11-08T00:00:00Z", jobId: "job-1",
  };
}

const english = (text: string) => /[A-Za-z]{3,}/.test(text.replace(/\$[^$]*\$/g, ""));

describe("문항 이름", () => {
  it("선택과목이 있으면 번호 앞에 과목을 붙이고, 없으면 번호만 쓴다", () => {
    expect(problemLabel({ number: "24", subject: "미적분" })).toBe("미적분 24번");
    expect(problemLabel({ number: "24", subject: "  " })).toBe("24번");
    expect(problemLabel({ number: "3", subject: null })).toBe("3번");
    expect(problemLabel({ number: "3" })).toBe("3번");
  });

  it("판본 비교도 바뀐 선택과목 문항을 과목과 번호로 부른다", () => {
    const before = sheet();
    const after = { ...before, problems: before.problems.map((p) => (p.id === "m24" ? { ...p, text: "x=25" } : p)) };
    expect(diffWorksheets(before, after).problems.map(problemLabel)).toEqual(["미적분 24번"]);
  });
});

describe("만드는 중에 실패한 문항", () => {
  async function document(missed: Missed, generating = true, selectedId = "m24") {
    const worksheet = sheet();
    const noop = () => undefined;
    await act(async () => root.render(createElement(WorksheetView, {
      stage: "document", worksheet, savedWorksheet: worksheet, selected: worksheet.problems.find((p) => p.id === selectedId) ?? null,
      locked: generating, editLocked: false, generating, missed, dirty: false, grid: false, preview: false, edition: "teacher",
      capabilities: { generation: true, extraction: true, reason: null }, fileInput: createRef<HTMLInputElement>(),
      onSelect: noop, onGrid: noop, onPreview: noop, onEditionChange: noop, onStage: noop, onChange: noop, onProblemChange: noop,
      onMove: noop, onUpload: noop, onGenerate: noop, onTranscribe: noop, onExport: noop,
      history: false, onHistory: noop, onRestore: noop, onRequestRevision: async () => { throw new Error("unused"); },
    })));
  }
  const rail = () => [...container.querySelectorAll("nav.problem-rail .problem-item")].map((item) => item.getAttribute("aria-label"));

  it("작업이 끝나기 전에도 레일과 편집 영역이 실패와 그 사유를 보여 준다", async () => {
    await document({ m24: failed });
    expect(rail()).toEqual(["1번 문항, 만드는 중", "미적분 24번 문항, 글 확인 필요"]);
    expect(container.querySelector(".solution-pending")).toBeNull();
    expect(container.querySelector(".solution-empty")?.textContent).toContain("해설을 만들지 못했어요");
    expect(container.querySelector(".solution-empty")?.textContent).toContain(SOURCE_MESSAGE);
    expect(container.querySelector(".editor-problem")?.getAttribute("aria-label")).toBe("미적분 24번 문제");
  });

  it("사유가 비어 있는 예전 작업은 사유 종류의 문장으로 보여 준다", async () => {
    await document({ m24: { problemId: "m24", reason: "failed", cause: "unknown", message: "" } }, false);
    expect(container.querySelector(".solution-empty")?.textContent).toContain("해설을 만드는 중 문제가 생겼어요.");
    expect(container.querySelector(".solution-empty")?.textContent).not.toContain("원문 조건을 확인한 뒤 다시 만들어 보세요.");
  });
});

describe("작업 카드의 실패 요약", () => {
  const labelOf = (id: string) => ({ p1: "1번", m24: "미적분 24번" } as Record<string, string>)[id];
  const summary = "1문항은 만들지 못했어요. 미적분 24번은 문항 글을 제대로 읽지 못했어요. 수식과 조건이 원본과 같은지 비교해 고친 뒤 다시 만들어 주세요.";

  it("만드는 중에도 실패한 문항 수를 알린다", async () => {
    await act(async () => root.render(createElement(JobProgress, {
      job: { id: "job-1", state: "running", completed: 1, total: 2, message: "", worksheetId: "worksheet-1", kind: "generate", missed: [failed] },
      connected: true, onReopen: vi.fn(), labelOf,
    })));
    expect(container.textContent).toContain("1문항은 만들지 못했어요.");
  });

  it("끝난 카드는 서버의 종류별 요약을 보이고, 목록은 과목과 번호, 사유 배지를 보인다", async () => {
    await act(async () => root.render(createElement(JobProgress, {
      job: { id: "job-1", state: "failed", completed: 2, total: 2, message: summary, worksheetId: "worksheet-1", kind: "generate", missed: [failed] },
      connected: false, onReopen: vi.fn(), labelOf, onShowMissed: vi.fn(),
    })));
    expect(container.textContent).toContain("1문항 해설을 만들었어요");
    expect(container.querySelector(".job-message")?.textContent).toBe(summary);
    await act(async () => [...container.querySelectorAll("button")].find((b) => b.textContent === "만들지 못한 문항 보기")?.click());
    const row = container.querySelector(".job-missed li")?.textContent ?? "";
    expect(row).toContain("미적분 24번");
    expect(row).toContain("글 확인 필요");
  });
});

/** The failures the job watch reports, as the last render saw them; reset by the test that mounts it. */
let seenMissed: Missed = {};
function JobWatchProbe() {
  const watch = useJobWatch({
    activeId: { current: "worksheet-1" }, dirtyRef: { current: false }, setError: vi.fn(), report: vi.fn(),
    showArrived: vi.fn(), showFinished: vi.fn(), setWorksheets: vi.fn(),
  });
  seenMissed = watch.missed;
  const { setJobId } = watch;
  useEffect(() => setJobId("job-1"), [setJobId]);
  return null;
}

describe("진행 스트림의 실패", () => {
  class FakeSource {
    static instances: FakeSource[] = [];
    onerror: (() => void) | null = null;
    private listeners: ((event: MessageEvent<string>) => void)[] = [];
    constructor(readonly url: string) { FakeSource.instances.push(this); }
    addEventListener(_name: string, listener: (event: MessageEvent<string>) => void) { this.listeners.push(listener); }
    close() { /* the hook closes the stream when it ends */ }
    emit(job: Job) { for (const listener of this.listeners) listener({ data: JSON.stringify(job) } as MessageEvent<string>); }
  }

  it("실패한 문항은 작업이 끝나기를 기다리지 않고 사유와 함께 화면에 넘어온다", async () => {
    FakeSource.instances = [];
    vi.stubGlobal("EventSource", FakeSource);
    vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 500 })));
    seenMissed = {};
    await act(async () => root.render(createElement(JobWatchProbe)));
    await act(async () => FakeSource.instances[0].emit({
      id: "job-1", state: "running", completed: 1, total: 2, message: "", worksheetId: "worksheet-1", kind: "generate", missed: [failed],
    }));
    expect(seenMissed).toEqual({ m24: failed });
  });
});

describe("화면에 영어 엔진 문구가 없다", () => {
  it("검산 목록은 예전에 저장된 영어 원인을 떼고, 영어뿐인 메시지는 상태 문장으로 바꾼다", async () => {
    const solution = {
      title: "풀이", summary: "", steps: [{ heading: "풀이", body: "설명", latex: "x=2" }], finalAnswer: "2", status: "draft" as const, model: null,
      acknowledgedChecks: [], document: [],
      checks: [
        { status: "warning" as const, message: "자동으로 확인하지 못한 부분이 있어요. 직접 확인해 주세요. (원인: Formula could not be decided (unchecked))" },
        { status: "fail" as const, message: "Math check failed." },
      ],
    };
    await act(async () => root.render(createElement(ReviewPanel, { solution, disabled: false, mustSave: false, onSolution: vi.fn() })));
    const text = container.querySelector(".check-list")?.textContent ?? "";
    expect(text).toContain("자동으로 확인하지 못한 부분이 있어요. 직접 확인해 주세요.");
    expect(text).not.toContain("원인");
    expect(english(text)).toBe(false);
  });
});
