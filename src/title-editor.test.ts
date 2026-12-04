import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { WorkspaceHeader } from "./ui";

let root: Root;
let container: HTMLDivElement;
const onRename = vi.fn();

async function key(target: Element, name: string) {
  await act(async () => { target.dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true, cancelable: true })); });
}

beforeEach(async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => root.render(createElement(WorkspaceHeader, {
    title: "10월 27일 해설지", worksheetOpen: true, busy: null, dirty: false, locked: false, menuOpen: false,
    deleteDisabled: false, onMenu: vi.fn(), onDelete: vi.fn(), onSave: vi.fn(), onRename,
  })));
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

describe("제목 편집 중의 문서 구조", () => {
  it("제목을 고치는 동안에도 h1 안에 입력칸이 남는다", async () => {
    await act(async () => container.querySelector<HTMLButtonElement>(".title-button")?.click());
    const heading = container.querySelector("h1");
    expect(heading).not.toBeNull();
    expect(heading?.querySelector(".title-input")).not.toBeNull();
    expect(container.querySelectorAll("h1")).toHaveLength(1);
    // The field keeps its place in the header row rather than escaping to the top bar.
    expect(heading?.closest(".workspace-header")).not.toBeNull();
  });

  it("Escape로 편집을 끝내면 h1 안의 제목 버튼으로 돌아간다", async () => {
    await act(async () => container.querySelector<HTMLButtonElement>(".title-button")?.click());
    await act(async () => key(container.querySelector<HTMLInputElement>(".title-input") as Element, "Escape"));
    const heading = container.querySelector("h1");
    expect(heading?.querySelector(".title-button")).not.toBeNull();
    expect(heading?.textContent).toBe("10월 27일 해설지");
    expect(container.querySelectorAll("h1")).toHaveLength(1);
  });
});
