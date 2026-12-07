import { act, createElement, createRef, useState } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { newProblem } from "./client";
import type { Worksheet } from "./client";
import { bandWidthShare } from "./ProblemsStage";
import { WorksheetView } from "./WorksheetView";

let root: Root;
let container: HTMLDivElement;
let latest: Worksheet;
let initial: () => Worksheet;

function seed(): Worksheet {
  return {
    id: "worksheet-1", title: "해설지", revision: 1, frame: "standard", audience: "h1s1",
    source: { kind: "pdf", name: "exam.pdf", url: "/source", pageCount: 1 } as Worksheet["source"],
    problems: [1, 2, 3].map((n, i) => ({ ...newProblem(i), id: `p${n}`, number: String(n), text: `${n}번 문제`, page: 1,
      crop: [0, (n - 1) / 3, 1, n / 3] as [number, number, number, number], figureCaptions: {} })),
    updatedAt: "2026-10-25T00:00:00Z", jobId: null,
  };
}

function Harness() {
  const [worksheet, setWorksheet] = useState(initial);
  const [selectedId, setSelectedId] = useState<string | null>("p1");
  latest = worksheet;
  const noop = () => undefined;
  return createElement(WorksheetView, {
    stage: "problems", worksheet, savedWorksheet: worksheet, selected: worksheet.problems.find((p) => p.id === selectedId) ?? null,
    locked: false, editLocked: false, generating: false, missed: {}, dirty: false, grid: false, preview: false, edition: "teacher",
    capabilities: { generation: true, extraction: true, reason: null }, fileInput: createRef<HTMLInputElement>(),
    onSelect: setSelectedId, onGrid: noop, onPreview: noop, onEditionChange: noop, onStage: noop, onChange: setWorksheet,
    onProblemChange: (problem) => setWorksheet((w) => ({ ...w, problems: w.problems.map((p) => p.id === problem.id ? problem : p) })),
    onMove: noop, onUpload: noop, onGenerate: noop, onTranscribe: noop, onExport: noop,
    history: false, onHistory: noop, onRestore: noop, onRequestRevision: async () => { throw new Error("unused"); },
  });
}

function button(text: string): HTMLButtonElement {
  const found = [...container.querySelectorAll("button")].find((b) => b.textContent?.includes(text));
  if (!found) throw new Error(`Missing button: ${text}`);
  return found;
}

/** What a reader sees of rendered math: KaTeX's HTML, without a MathML copy that would repeat the TeX source. */
function visibleText(element: Element | null | undefined): string {
  const copy = element?.cloneNode(true) as Element | undefined;
  for (const hidden of copy?.querySelectorAll(".katex-mathml") ?? []) hidden.remove();
  return copy?.textContent ?? "";
}

async function show(next: Worksheet) {
  await act(async () => root.unmount());
  container.remove();
  initial = () => next;
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => root.render(createElement(Harness)));
}

beforeEach(async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  initial = seed;
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => root.render(createElement(Harness)));
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("문항 인식 확인", () => {
  it("확인 완료 버튼은 이 문항을 확인하고 다음 확인할 문항으로 넘어간다", async () => {
    // When
    await act(async () => button("확인하고 다음 문항으로").click());
    // Then: the next problem is open and the keyboard is on its heading, not lost with the replaced button
    expect(latest.problems.map((p) => p.confirmed)).toEqual([true, false, false]);
    const heading = container.querySelector(".problem-review h2");
    expect(heading?.textContent).toBe("2번 문제");
    expect(document.activeElement).toBe(heading);
  });

  it("마지막 문항을 확인하면 포커스가 확인된 줄의 버튼으로 간다", async () => {
    const base = seed();
    await show({ ...base, problems: base.problems.map((p, i) => i === 0 ? p : { ...p, confirmed: true }) });
    const confirm = container.querySelector<HTMLButtonElement>(".confirm-bar button.primary");
    expect(confirm?.textContent).toBe("확인 완료");
    await act(async () => confirm?.click());
    expect(latest.problems.every((p) => p.confirmed)).toBe(true);
    expect(document.activeElement).toBe(container.querySelector(".confirm-bar.confirmed button"));
  });

  it("남은 문항 일괄 확인은 확인 대화상자에서 동의할 때만 모두 확인한다", async () => {
    // Given: the trigger opens the dialog and changes nothing by itself.
    await act(async () => button("남은 3문항 모두 확인").click());
    expect(latest.problems.every((p) => !p.confirmed)).toBe(true);
    // When: the teacher cancels.
    await act(async () => button("닫기").click());
    expect(latest.problems.every((p) => !p.confirmed)).toBe(true);
    // When: the teacher confirms the outcome.
    await act(async () => button("남은 3문항 모두 확인").click());
    await act(async () => button("모두 확인으로 표시").click());
    expect(latest.problems.every((p) => p.confirmed)).toBe(true);
    // Then: the trigger is gone, so the keyboard lands on the step's next action
    expect(document.activeElement).toBe(button("해설지 양식 선택"));
  });

  it("문항 위치를 아는 원문은 그 부분만 보여 주고, 쪽 전체로 바꿔 볼 수 있다", async () => {
    expect(container.querySelector(".source-crop img")).not.toBeNull();
    await act(async () => button("쪽 전체 보기").click());
    expect(container.querySelector(".source-crop")).toBeNull();
    expect(container.querySelector(".source-image")).not.toBeNull();
  });

  it("띠는 쪽 전체 폭 기준 2.5배까지만 키우고, 그보다 짧은 띠는 창을 다 채우지 않고 가운데에 둔다", async () => {
    // Given: a tight band a fifth of the page wide (a short problem) and a column-wide band (half the page)
    const base = seed();
    const tight: [number, number, number, number] = [0.1, 0.2, 0.3, 0.3];
    const column: [number, number, number, number] = [0.05, 0.2, 0.55, 0.6];
    await show({ ...base, problems: base.problems.map((p) => p.id === "p1" ? { ...p, crop: tight } : p.id === "p2" ? { ...p, crop: column } : p) });
    // Then: the tight band's box takes 2.5 × 0.2 = half the pane (the page shown at 2.5×, not 5×) ...
    const box = container.querySelector<HTMLElement>(".source-crop");
    expect(box?.style.inlineSize).toBe("50.00%");
    expect(Number.parseFloat(box?.querySelector("img")?.style.width ?? "")).toBeCloseTo(500);  // the page is still sized against the box
    // ... and the column band, which fits under the cap, fills the pane as before.
    await act(async () => [...container.querySelectorAll<HTMLButtonElement>(".problem-rail .problem-item")][1].click());
    expect(container.querySelector<HTMLElement>(".source-crop")?.style.inlineSize).toBe("100.00%");
    expect(bandWidthShare([0, 0, 1, 1])).toBe(1);
    expect(bandWidthShare([0, 0, 0.4, 1])).toBe(1);
    expect(bandWidthShare([0, 0, 0.2, 1])).toBeCloseTo(0.5);
  });

  it("인식한 문제는 렌더된 수식으로 먼저 읽고, $…$ 원문은 고치는 칸에서만 만난다", async () => {
    // Given: a recognised problem with a $$ block and a boxed Hangul blank (the shapes that showed source, 2026-11-17)
    const base = seed();
    const text = "다음 $$x^2-4=0$$ 의 해는 $\\boxed{(가)}$ 이다.\n① 1  ② 2";
    await show({ ...base, problems: base.problems.map((p) => p.id === "p1" ? { ...p, text } : p) });
    const pane = container.querySelector(".recognition-pane");
    const rendered = pane?.querySelector(".recognized-text");
    const field = pane?.querySelector("textarea");
    // Then: the rendered text comes first, under its name, with no source in what the teacher reads (screen readers
    // get each formula's readable text as the name of its math node)
    expect(rendered?.querySelector(".field-hint")?.textContent).toBe("인식한 문제");
    expect(rendered?.querySelectorAll(".katex").length).toBe(2);
    const shown = visibleText(rendered);
    expect(shown).not.toContain("$");
    expect(shown).not.toContain("boxed");
    expect(shown).toContain("(가)");
    expect(rendered?.querySelector("code")).toBeNull();
    expect(rendered && field && rendered.compareDocumentPosition(field) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    // And: the edit field says it is for fixing, holds the source, and there is no second preview under it
    expect(field?.closest("label")?.firstChild?.textContent).toBe("틀린 곳은 여기서 고쳐요");
    expect(field?.value).toBe(text);
    expect(pane?.querySelectorAll(".problem-preview").length).toBe(1);
    // And: a recognised problem without any formula is still shown rendered first
    await act(async () => container.querySelector<HTMLButtonElement>('[aria-label^="2번 문항"]')?.click());
    expect(container.querySelector(".recognized-text")?.textContent).toContain("2번 문제");
  });

  it("글자 파일의 문항은 '문제' 칸이 먼저이고, 수식이 있을 때만 미리보기가 붙는다", async () => {
    const base = seed();
    await show({ ...base, source: { kind: "text", name: "기본.txt", pageCount: 1, url: "/api/source" } });
    const pane = container.querySelector(".recognition-pane");
    expect(pane?.querySelector(".recognized-text")).toBeNull();
    expect(pane?.querySelector("textarea")?.closest("label")?.firstChild?.textContent).toBe("문제");
    expect(pane?.querySelector(".problem-preview")).toBeNull();
    const area = pane?.querySelector<HTMLTextAreaElement>("textarea");
    const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set;
    await act(async () => { setter?.call(area, "해 $$x=2$$ 와 $y=3$"); area?.dispatchEvent(new Event("input", { bubbles: true })); });
    const preview = container.querySelector(".problem-preview");
    expect(preview?.querySelector(".field-hint")?.textContent).toBe("미리보기");
    expect(preview?.querySelectorAll(".katex").length).toBe(2);
    expect(area && preview && area.compareDocumentPosition(preview) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});

describe("스캔 읽기 안내", () => {
  it("글자 파일에 문항을 추가해도 스캔 읽기 안내를 띄우지 않고, 빈 문항을 채우라고 알린다", async () => {
    await show({ ...seed(), source: { kind: "text", name: "기본_5문항.txt", pageCount: 1, url: "/api/source" } });
    expect(container.querySelector(".transcribe-action")).toBeNull();
    await act(async () => button("문항 추가").click());
    expect(container.querySelector(".transcribe-action")).toBeNull();
    expect(container.querySelector(".recognition-pane .notice")).not.toBeNull();
  });

  it("아직 읽지 않은 스캔에서만 스캔 읽기 안내를 띄운다", async () => {
    await show({
      ...seed(), source: { kind: "image", name: "scan.png", pageCount: 1, url: "/api/source" },
      problems: [{ ...newProblem(0), id: "s1", number: "1", page: 1 }],
    });
    expect(container.querySelector(".transcribe-action")).not.toBeNull();
    expect(container.querySelector(".recognition-pane .notice")).toBeNull();
  });

  it("한글·Word 파일은 그 파일을 읽으라고 안내하고, 스캔이라고 부르지 않는다", async () => {
    // Given: a 한글 file the server drew as a 2-page PDF, each page waiting to be read
    await show({
      ...seed(), source: { kind: "pdf", name: "1학기 중간 대비.hwp", pageCount: 2, url: "/api/source" },
      problems: [{ ...newProblem(0, 1), id: "h1", number: "1" }, { ...newProblem(1, 2), id: "h2", number: "2" }],
    });
    // Then: the card and its button name the 한글 file, not a scan
    const card = container.querySelector(".transcribe-action");
    expect(card?.textContent).toContain("한글 파일을 읽어 문항으로 나눠요");
    expect(card?.textContent).not.toContain("스캔");
    expect(button("한글 파일 읽기")).not.toBeNull();
    // And: a Word file says Word
    await show({
      ...seed(), source: { kind: "pdf", name: "worksheet.DOCX", pageCount: 1, url: "/api/source" },
      problems: [{ ...newProblem(0, 1), id: "w1", number: "1" }],
    });
    expect(button("Word 파일 읽기")).not.toBeNull();
  });

  it("수식이 글자로 저장되지 않은 PDF는 왜 이미지를 읽는지와 걸리는 시간을 말하고, 스캔이라고 부르지 않는다", async () => {
    // Given: a 20-page HWP export whose text layer lost its math, so the upload left every page waiting for its image
    await show({
      ...seed(), source: { kind: "pdf", name: "수학영역_문제지.pdf", pageCount: 20, url: "/api/source", unreadable: "math" },
      problems: [1, 2, 3].map((page) => ({ ...newProblem(page - 1, page), id: `m${page}`, number: "1" })),
    });
    // Then: the card says the formulas are not stored as text, how many pages are read and that it takes minutes
    const card = container.querySelector(".transcribe-action");
    expect(card?.textContent).toContain("수식이 글자로 저장되지 않아");
    expect(card?.textContent).toContain("3쪽을 이미지로 읽어야");
    expect(card?.textContent).toContain("몇 분 걸릴 수 있어요");
    expect(card?.textContent).not.toContain("스캔");
    expect(button("쪽 이미지 읽기")).not.toBeNull();
    // And: a scanned PDF (no text layer at all) keeps the scan wording
    await show({
      ...seed(), source: { kind: "pdf", name: "scan.pdf", pageCount: 1, url: "/api/source", unreadable: "scan" },
      problems: [{ ...newProblem(0, 1), id: "s1", number: "1" }],
    });
    expect(button("스캔한 쪽 읽기")).not.toBeNull();
  });

  it("글자 PDF 안의 스캔 쪽만 읽기 안내를 띄우고, 그 쪽의 빈 자리에는 채우라는 안내를 띄우지 않는다", async () => {
    // Given: a printed page 1 with three located problems and a scanned page 2 the upload left as a placeholder
    const printed = seed();
    await show({
      ...printed, source: { kind: "pdf", name: "exam.pdf", url: "/source", pageCount: 2 },
      problems: [...printed.problems, { ...newProblem(3, 2), id: "s2", number: "4" }],
    });
    // Then: the scan card names page 2 and keeps the printed problems
    expect(container.querySelector(".transcribe-action")?.textContent).toContain("2쪽은 글자를 꺼낼 수 없어");
    expect(container.querySelector(".transcribe-action")?.textContent).toContain("다른 쪽의 문항은 그대로 두어요");
    // And: the placeholder reads as waiting to be read, not as an empty problem to fill
    const placeholder = container.querySelector<HTMLButtonElement>('[aria-label^="4번 문항"]');
    expect(placeholder?.textContent).toContain("아직 읽은 내용이 없어요");
    await act(async () => placeholder?.click());
    expect(container.querySelector(".recognition-pane .notice")).toBeNull();
  });

  it("글자 PDF에 선생님이 넣은 빈 문항은 스캔 쪽으로 보지 않는다", async () => {
    await act(async () => button("문항 추가").click());
    expect(container.querySelector(".transcribe-action")).toBeNull();
    expect(container.querySelector(".recognition-pane .notice")?.textContent).toContain("문항 내용이 비어 있어요");
  });
});

describe("읽기 점검과 문항 수", () => {
  it("서버가 읽기 점검에서 찾은 문항은 타일과 검토 창에 이유를 보이고, 확인하면 사라진다", async () => {
    // Given: the reading of 2번 holds two problems (QA 2026-11-09: 미적분 24번이 23번에 합쳐짐)
    const sheet = seed();
    const issue = "배점 표시가 2번 나와요. 두 문항이 하나로 합쳐졌는지 확인해 주세요.";
    await show({ ...sheet, problems: sheet.problems.map((p) => p.id === "p2" ? { ...p, readIssues: [issue] } : p) });
    // Then: the list says which problem to look at before anything is made
    expect(container.textContent).toContain("읽은 내용을 다시 봐야 할 문항이 1개 있어요");
    await act(async () => button("첫 문항 보기").click());
    expect(container.querySelector(".read-issues")?.textContent).toBe(issue);
    // When: the teacher edits the text, the server's finding no longer describes it
    const area = container.querySelector<HTMLTextAreaElement>(".recognition-pane textarea");
    const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set;
    await act(async () => { setter?.call(area, "2번 문제 고침"); area?.dispatchEvent(new Event("input", { bubbles: true })); });
    expect(latest.problems[1].readIssues).toEqual([]);
    expect(container.querySelector(".read-issues")).toBeNull();
  });

  it("읽기 전 스캔 쪽은 문항 수에 세지 않고, 글자 층이 알려 준 번호는 문항으로 센다", async () => {
    // Given: a scan of two pages, one placeholder a page
    await show({
      ...seed(), source: { kind: "pdf", name: "scan.pdf", pageCount: 2, url: "/api/source", unreadable: "scan" },
      problems: [1, 2].map((page) => ({ ...newProblem(page - 1, page), id: `s${page}`, number: "1" })),
    });
    expect(container.querySelector(".page-title-meta")?.textContent).toBe("2쪽 읽기 전");
    // And: a PDF whose text layer named its problems shows them as the problems to confirm
    await show({
      ...seed(), source: { kind: "pdf", name: "exam.pdf", pageCount: 2, url: "/api/source", unreadable: "math" },
      problems: [["1", 1], ["2", 1], ["3", 2]].map(([number, page], i) => ({
        ...newProblem(i, page as number), id: `m${i}`, number: number as string, expectedChoices: 5 })),
    });
    expect(container.querySelector(".page-title-meta")?.textContent).toBe("0 / 3 확인");
    expect(button("쪽 이미지 읽기")).not.toBeNull();
  });

  it("홀수형과 짝수형이 함께 든 파일은 한 형만 읽었다고 알린다", async () => {
    await show({
      ...seed(), source: { kind: "pdf", name: "수능.pdf", pageCount: 40, url: "/api/source",
        skippedForm: { kept: "홀수형", skipped: "짝수형", pages: Array.from({ length: 20 }, (_, i) => i + 21) } },
    });
    const note = container.querySelector(".source-row-note")?.textContent ?? "";
    expect(note).toContain("홀수형만 읽고");
    expect(note).toContain("짝수형(21~40쪽)");
  });

  it("풀이에 필요 없는 그림이 붙은 문항도 타일에 그림이 있다고 표시한다", async () => {
    const sheet = seed();
    const asset = { id: "a1", problemId: "p1", mediaType: "image/png", contentHash: `sha256:${"0".repeat(64)}`,
      source: { sourceId: null, documentHash: null, page: 1, crop: [0, 0, 1, 1] } };
    await show({ ...sheet, problems: sheet.problems.map((p) => p.id === "p1" ? { ...p, assets: [asset] } as unknown as typeof p : p) });
    const labels = [...container.querySelectorAll(".problem-item")].map((item) => item.getAttribute("aria-label"));
    expect(labels[0]).toContain("그림 있음");
    expect(labels[1]).not.toContain("그림 있음");
  });
});

describe("표·그림 조건 삭제 확인", () => {
  function withConditions(): Worksheet {
    const base = seed();
    const [first, ...rest] = base.problems;
    return { ...base, problems: [{ ...first, needsFigure: true, figureFacts: ["$AB=5$", ""],
      blocks: [{ id: "t1", kind: "table", rows: [["x", "y"], ["1", "2"]] }], figureLayout: { t1: "below" } }, ...rest] };
  }
  const dialog = () => container.querySelector(".alert-dialog");
  function element<T extends Element>(selector: string): T {
    const found = container.querySelector<T>(selector);
    if (!found) throw new Error(`Missing test element: ${selector}`);
    return found;
  }

  it("내용이 있는 그림 조건은 확인 대화상자에서 동의할 때만 지우고, 빈 줄은 바로 지운다", async () => {
    await show(withConditions());
    // Given: the trigger opens the dialog and changes nothing by itself.
    await act(async () => element<HTMLButtonElement>('button[aria-label="그림 조건 1 삭제"]').click());
    expect(dialog()?.textContent).toContain("그림 조건 1을 삭제할까요?");
    expect(latest.problems[0].figureFacts).toEqual(["$AB=5$", ""]);
    // When: the teacher closes it.
    await act(async () => button("닫기").click());
    expect(latest.problems[0].figureFacts).toEqual(["$AB=5$", ""]);
    // When: the teacher confirms.
    await act(async () => element<HTMLButtonElement>('button[aria-label="그림 조건 1 삭제"]').click());
    await act(async () => button("조건 삭제").click());
    expect(latest.problems[0].figureFacts).toEqual([""]);
    // An empty line has nothing to lose: it goes without a question.
    await act(async () => element<HTMLButtonElement>('button[aria-label="그림 조건 1 삭제"]').click());
    expect(dialog()).toBeNull();
    expect(latest.problems[0].figureFacts).toEqual([]);
  });

  it("내용이 있는 표는 확인 대화상자에서 동의할 때만 지우고, 빈 표는 바로 지운다", async () => {
    await show(withConditions());
    const menuItem = (text: string) => {
      const found = [...container.querySelectorAll<HTMLButtonElement>("[role=menuitem]")].find((item) => item.textContent?.includes(text));
      if (!found) throw new Error(`Missing menu item: ${text}`);
      return found;
    };
    await act(async () => element<HTMLButtonElement>(".table-edit [aria-haspopup=menu]").click());
    await act(async () => menuItem("표 삭제").click());
    expect(dialog()?.textContent).toContain("표 1을 삭제할까요?");
    expect(latest.problems[0].blocks).toHaveLength(1);
    await act(async () => button("닫기").click());
    expect(latest.problems[0].blocks).toHaveLength(1);
    await act(async () => element<HTMLButtonElement>(".table-edit [aria-haspopup=menu]").click());
    await act(async () => menuItem("표 삭제").click());
    await act(async () => button("표 삭제").click());
    expect(latest.problems[0].blocks).toEqual([]);
    expect(latest.problems[0].figureLayout).toEqual({});
    // An empty grid goes without a question.
    await act(async () => button("문제에 표 추가").click());
    await act(async () => element<HTMLButtonElement>(".table-edit [aria-haspopup=menu]").click());
    await act(async () => menuItem("표 삭제").click());
    expect(dialog()).toBeNull();
    expect(latest.problems[0].blocks).toEqual([]);
  });
});
