import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PdfPreview } from "./PdfPreview";
import { isIOS } from "./platform";
import { newProblem } from "./client";
import type { Solution, Worksheet } from "./client";

const api = vi.hoisted(() => ({ previewPdf: vi.fn() }));
vi.mock("./client", async (importOriginal) => ({ ...await importOriginal<typeof import("./client")>(), ...api }));

const worksheet: Worksheet = {
  id: "worksheet-1", title: "해설지", revision: 1, frame: "standard", audience: "auto", source: null,
  problems: [{ ...newProblem(0, 1), id: "p1", number: "1", text: "1번", confirmed: true }],
  updatedAt: "2026-11-08T00:00:00Z", jobId: null,
};
const IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1";
const MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15";

let root: Root;
let container: HTMLDivElement;

function agent(userAgent: string, maxTouchPoints = 0) {
  Object.defineProperty(window.navigator, "userAgent", { value: userAgent, configurable: true });
  Object.defineProperty(window.navigator, "platform", { value: "MacIntel", configurable: true });
  Object.defineProperty(window.navigator, "maxTouchPoints", { value: maxTouchPoints, configurable: true });
}

async function show(sheet: Worksheet = worksheet, onExport = vi.fn()) {
  await act(async () => root.render(createElement(PdfPreview, { worksheet: sheet, edition: "teacher", onEditionChange: vi.fn(), onExport })));
  // The preview waits 600ms for further edits before it asks the server.
  await act(async () => { await vi.advanceTimersByTimeAsync(700); });
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("URL", { ...URL, createObjectURL: vi.fn(() => "blob:preview"), revokeObjectURL: vi.fn() });
  api.previewPdf.mockResolvedValue(new Blob(["%PDF-1.7"], { type: "application/pdf" }));
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("PDF 미리보기와 iOS", () => {
  it("iPhone에서는 첫 쪽만 보이는 프레임 대신 새 탭에서 여는 링크와 한 줄 안내를 보여 준다", async () => {
    agent(IPHONE);
    await show();
    expect(container.querySelector("iframe")).toBeNull();
    const link = container.querySelector<HTMLAnchorElement>(".pdf-open-only a");
    expect(link?.getAttribute("href")).toBe("blob:preview");
    expect(link?.getAttribute("target")).toBe("_blank");
    expect(link?.textContent).toContain("새 탭에서 PDF 열기");
    expect(container.querySelector(".pdf-open-only p")?.textContent).toContain("첫 쪽만 보여요");
  });

  it("다른 브라우저에서는 그대로 프레임에 보여 준다", async () => {
    agent(MAC);
    await show();
    expect(container.querySelector("iframe.pdf-preview-frame")?.getAttribute("src")).toContain("blob:preview");
    expect(container.querySelector(".pdf-open-only")).toBeNull();
  });

  it("iPad는 터치가 있는 Mac으로 자신을 알리므로 iOS로 본다", () => {
    expect(isIOS({ userAgent: MAC, platform: "MacIntel", maxTouchPoints: 5 })).toBe(true);
    expect(isIOS({ userAgent: MAC, platform: "MacIntel", maxTouchPoints: 0 })).toBe(false);
    expect(isIOS({ userAgent: IPHONE, platform: "iPhone", maxTouchPoints: 5 })).toBe(true);
  });
});

const approved: Solution = {
  title: "풀이", summary: "", finalAnswer: "$x=4$", checks: [], acknowledgedChecks: [], status: "approved", model: null,
  steps: [{ heading: "옮긴다", body: "양변에서 3을 빼면", latex: "2x=8" }],
};
const sheet = (...solutions: (Solution | null)[]): Worksheet => ({
  ...worksheet, problems: solutions.map((solution, index) => ({ ...newProblem(index), text: `${index + 1}번`, confirmed: true, solution })),
});
const exportButton = () => container.querySelector<HTMLButtonElement>("button[aria-label='PDF로 내보내기']");
const exportNoteText = () => container.querySelector(".pdf-export-note")?.textContent ?? null;

describe("미리보기의 PDF로 내보내기", () => {
  // QA 2026-11-08: the button stayed enabled while the export was refused; it now follows the export rule itself.
  it("승인한 문항이 없으면 꺼져 있고, 왜 꺼졌는지 버튼 옆에 쓴다", async () => {
    agent(MAC);
    await show(sheet({ ...approved, status: "draft" }, null));
    expect(exportButton()?.disabled).toBe(true);
    expect(exportNoteText()).toContain("승인한 문항이 없어 아직 내보낼 수 없어요.");
    expect(exportButton()?.getAttribute("aria-describedby")).toBe(container.querySelector(".pdf-export-note")?.id);
  });

  it("일부만 승인했으면 켜져 있고, 해설 없이 실릴 문항 수를 먼저 말한다", async () => {
    agent(MAC);
    const onExport = vi.fn();
    await show(sheet(approved, { ...approved, status: "draft" }, null), onExport);
    expect(exportNoteText()).toBe("해설이 없는 1문항과 아직 승인하지 않은 1문항은 문제만 실려요.");
    expect(exportButton()?.disabled).toBe(false);
    await act(async () => exportButton()?.click());
    expect(onExport).toHaveBeenCalledTimes(1);
  });

  it("모두 승인했으면 안내 없이 내보낸다", async () => {
    agent(MAC);
    await show(sheet(approved, approved));
    expect(exportNoteText()).toBeNull();
    expect(exportButton()?.disabled).toBe(false);
  });
});
