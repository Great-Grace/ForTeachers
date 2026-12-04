import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { WorkspaceHeader } from "./ui";

let root: Root;
let container: HTMLDivElement;
const onRename = vi.fn();
const onDelete = vi.fn();

function element<T extends Element>(selector: string): T {
  const found = container.querySelector<T>(selector);
  if (!found) throw new Error(`Missing test element: ${selector}`);
  return found;
}
async function key(target: Element, name: string) {
  await act(async () => { target.dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true, cancelable: true })); });
}
async function type(input: HTMLInputElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
  if (!setter) throw new Error("Native input setter is unavailable");
  await act(async () => { setter.call(input, value); input.dispatchEvent(new Event("input", { bubbles: true })); });
}

beforeEach(async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => root.render(createElement(WorkspaceHeader, {
    title: "10월 27일 해설지", worksheetOpen: true, busy: null, dirty: false, locked: false, menuOpen: false,
    deleteDisabled: false, onMenu: vi.fn(), onDelete, onSave: vi.fn(), onRename,
  })));
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

describe("머리글 제목 바로 고치기", () => {
  it("Enter로 새 제목을 저장 경로에 넘기고 제목 버튼으로 초점을 돌린다", async () => {
    await act(async () => element<HTMLButtonElement>(".title-button").click());
    const input = element<HTMLInputElement>(".title-input");
    expect(input.value).toBe("10월 27일 해설지");
    expect(document.activeElement).toBe(input);
    await type(input, "  2학기 중간 해설지 ");
    await key(input, "Enter");
    expect(onRename).toHaveBeenCalledTimes(1);
    expect(onRename).toHaveBeenCalledWith("2학기 중간 해설지");
    expect(container.querySelector(".title-input")).toBeNull();
    expect(document.activeElement).toBe(element(".title-button"));
  });

  it("Escape는 입력을 버리고 원래 제목을 되돌린다", async () => {
    await act(async () => element<HTMLButtonElement>(".title-button").click());
    await type(element<HTMLInputElement>(".title-input"), "버릴 제목");
    await key(element(".title-input"), "Escape");
    expect(onRename).not.toHaveBeenCalled();
    expect(element(".workspace-header h1").textContent).toBe("10월 27일 해설지");
    expect(document.activeElement).toBe(element(".title-button"));
  });
});

describe("머리글 더보기 메뉴", () => {
  it("키보드로 열어 삭제에 닿고, Escape로 닫으면 초점이 메뉴 버튼으로 돌아온다", async () => {
    const trigger = element<HTMLButtonElement>("[aria-haspopup=menu]");
    expect(trigger.getAttribute("aria-expanded")).toBe("false");
    expect(container.querySelector("[role=menuitem]")).toBeNull();
    trigger.focus();
    await key(trigger, "ArrowDown");
    expect(trigger.getAttribute("aria-expanded")).toBe("true");
    const item = element<HTMLButtonElement>("[role=menu] [role=menuitem]");
    expect(item.textContent).toBe("이 해설지 삭제");
    expect(document.activeElement).toBe(item);
    await key(item, "Escape");
    expect(container.querySelector("[role=menu]")).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it("삭제 항목을 고르면 메뉴를 닫고 삭제 확인으로 넘어간다", async () => {
    await act(async () => element<HTMLButtonElement>("[aria-haspopup=menu]").click());
    await act(async () => element<HTMLButtonElement>("[role=menuitem]").click());
    expect(onDelete).toHaveBeenCalledOnce();
    expect(container.querySelector("[role=menu]")).toBeNull();
  });
});
