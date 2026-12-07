import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { VersionHistory, versionName } from "./VersionHistory";
import { newProblem } from "./client";
import type { Worksheet } from "./client";

const api = vi.hoisted(() => ({ getWorksheetVersions: vi.fn(), getWorksheetVersion: vi.fn() }));
vi.mock("./client", async (importOriginal) => ({ ...await importOriginal<typeof import("./client")>(), ...api }));

let root: Root;
let container: HTMLDivElement;

const worksheet: Worksheet = {
  id: "worksheet-1", title: "해설지", revision: 3, frame: "standard", audience: "auto", source: null,
  problems: [{ ...newProblem(0, 1), id: "p1", number: "1", text: "지금 글", confirmed: true }],
  updatedAt: "2026-11-08T00:00:00Z", jobId: null,
};

function element<T extends Element>(selector: string): T {
  const found = container.querySelector<T>(selector);
  if (!found) throw new Error(`Missing test element: ${selector}`);
  return found;
}
function button(text: string): HTMLButtonElement {
  // A version row carries its time and approval count after the name, so the name is matched on its own.
  const found = [...container.querySelectorAll("button")].find((node) => (node.querySelector("strong") ?? node).textContent?.trim() === text);
  if (!found) throw new Error(`Missing button: ${text}`);
  return found;
}

beforeEach(async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  api.getWorksheetVersions.mockResolvedValue([3, 2, 1].map((revision) => ({
    revision, updatedAt: `2026-11-0${revision}T00:00:00Z`, problemCount: 1, approvedCount: 0 })));
  api.getWorksheetVersion.mockResolvedValue({ ...worksheet, revision: 2, problems: [{ ...worksheet.problems[0], text: "예전 글" }] });
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => root.render(createElement(VersionHistory, { worksheet, disabled: false, dirty: false, onRestore: vi.fn(), onClose: vi.fn() })));
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("판본 이름", () => {
  it("저장된 판본은 목록·비교 제목·되돌리기 확인·비교 열 어디서나 'N판' 하나로 부른다", async () => {
    expect([...container.querySelectorAll(".version-row strong")].map((node) => node.textContent)).toEqual(["3판", "2판", "1판"]);
    expect(container.textContent).not.toContain("버전 ");
    await act(async () => button("2판").click());
    expect(element(".compare-title strong").textContent).toBe("2판과 지금");
    expect([...container.querySelectorAll(".diff-cell-label")].map((node) => node.textContent)).toEqual(["2판", "지금"]);
    await act(async () => button("이 판본으로 되돌리기").click());
    expect(element(".alert-dialog").textContent).toContain("2판으로 되돌릴까요?");
  });

  it("'판'은 받침이 있어 조사가 늘 '으로'·'과'다", () => {
    expect([1, 2, 3, 6, 7, 8, 10].map(versionName)).toEqual(["1판", "2판", "3판", "6판", "7판", "8판", "10판"]);
  });
});
