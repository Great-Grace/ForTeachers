import { act, createElement, Fragment, useState } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AlertDialog, Menu, MenuAction, Segmented } from "./controls";

let root: Root;
let container: HTMLDivElement;

function element<T extends Element>(selector: string): T {
  const found = container.querySelector<T>(selector);
  if (!found) throw new Error(`Missing test element: ${selector}`);
  return found;
}
async function click(target: Element) {
  await act(async () => (target as HTMLElement).click());
}
async function key(target: Element, name: string) {
  await act(async () => { target.dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true, cancelable: true })); });
}
/** A menu whose segmented control sits above its actions, the shape of the export menu (5.17). */
function ExportMenu() {
  const [edition, setEdition] = useState<"teacher" | "student">("teacher");
  return createElement(Menu, {
    label: "내보내기", trigger: "내보내기",
    // biome-ignore lint/correctness/noChildrenProp: Menu takes a render prop; createElement cannot pass a function child.
    children: () => createElement(Fragment, null,
      createElement(Segmented<"teacher" | "student">, {
        label: "판본", value: edition, onChange: setEdition,
        options: [{ value: "teacher", label: "교사용" }, { value: "student", label: "학생용" }],
      }),
      createElement(MenuAction, { onSelect: () => undefined }, "PDF"),
      createElement(MenuAction, { disabled: true, onSelect: () => undefined }, "한글")),
  });
}

/** A page-level button that opens the alert dialog, inside a surface (the version drawer) that also listens for keys. */
function DialogPage({ onSurfaceKey }: { readonly onSurfaceKey?: (key: string) => void }) {
  const [open, setOpen] = useState(false);
  return createElement("div", { className: "surface", onKeyDown: (event: { key: string }) => onSurfaceKey?.(event.key) },
    createElement("button", { type: "button", onClick: () => setOpen(true) }, "해설지 삭제"),
    createElement(AlertDialog, {
      open, title: "삭제할까요?", description: "되돌릴 수 없어요.", confirmLabel: "삭제", tone: "danger",
      onConfirm: () => setOpen(false), onCancel: () => setOpen(false),
    }));
}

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
});

describe("내보내기 메뉴의 판본 선택", () => {
  it("방향 키가 툴바처럼 판본을 바꾸고, 그룹 끝에서 위아래 키로 메뉴 항목에 가며, Escape는 메뉴 버튼으로 돌아온다", async () => {
    await act(async () => root.render(createElement(ExportMenu)));
    const trigger = element<HTMLButtonElement>("[aria-haspopup=menu]");
    trigger.focus();
    await click(trigger);
    expect(element("[role=menu]")).not.toBeNull();
    const action = element<HTMLButtonElement>("[role=menuitem]");
    expect(document.activeElement).toBe(action);
    const radios = [...container.querySelectorAll<HTMLInputElement>(".segment input")];
    expect(radios.map((radio) => radio.checked)).toEqual([true, false]);

    // Up from the item lands on the chosen radio, not on the last one of the group (roving radio).
    await key(action, "ArrowUp");
    expect(document.activeElement).toBe(radios[0]);
    // Inside the group the arrow changes the choice, as the toolbar's native radios do (QA 2026-11-21).
    await key(radios[0], "ArrowDown");
    expect(document.activeElement).toBe(radios[1]);
    expect(radios.map((radio) => radio.checked)).toEqual([false, true]);
    // Down past the last radio walks out to the file items and keeps the choice.
    await key(radios[1], "ArrowDown");
    expect(document.activeElement).toBe(action);
    expect(radios.map((radio) => radio.checked)).toEqual([false, true]);
    await key(action, "ArrowUp");
    expect(document.activeElement).toBe(radios[1]);
    await key(radios[1], "ArrowUp");
    expect(document.activeElement).toBe(radios[0]);
    expect(radios.map((radio) => radio.checked)).toEqual([true, false]);
    await key(radios[0], "Enter");
    expect(radios.map((radio) => radio.checked)).toEqual([true, false]);

    await key(document.activeElement as Element, "Escape");
    expect(container.querySelector("[role=menu]")).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it("좌우 키는 그룹 안에서 돌며 판본을 고르고, 초점만 있는 라디오는 Space로 고른다", async () => {
    await act(async () => root.render(createElement(ExportMenu)));
    const trigger = element<HTMLButtonElement>("[aria-haspopup=menu]");
    trigger.focus();
    await click(trigger);
    const action = element<HTMLButtonElement>("[role=menuitem]");
    const radios = [...container.querySelectorAll<HTMLInputElement>(".segment input")];

    // Down from the last item wraps to the chosen radio.
    await key(action, "ArrowDown");
    expect(document.activeElement).toBe(radios[0]);
    await key(radios[0], "ArrowRight");
    expect(document.activeElement).toBe(radios[1]);
    expect(radios.map((radio) => radio.checked)).toEqual([false, true]);
    await key(radios[1], "ArrowRight");
    expect(document.activeElement).toBe(radios[0]);
    expect(radios.map((radio) => radio.checked)).toEqual([true, false]);
    await key(radios[0], "ArrowLeft");
    expect(radios.map((radio) => radio.checked)).toEqual([false, true]);

    radios[0].focus();
    await key(radios[0], " ");
    expect(radios.map((radio) => radio.checked)).toEqual([true, false]);
    expect(container.querySelector("[role=menu]")).not.toBeNull();
  });

  it("힌트가 있는 항목의 접근성 이름은 형식과 힌트 사이를 띄운다", async () => {
    await act(async () => root.render(createElement(Menu, {
      label: "내보내기", trigger: "내보내기",
      // biome-ignore lint/correctness/noChildrenProp: Menu takes a render prop; createElement cannot pass a function child.
      children: () => createElement(MenuAction, { hint: "편집용", onSelect: () => undefined }, "한글(HWPX)"),
    })));
    await click(element("[aria-haspopup=menu]"));
    expect(element("[role=menuitem]").getAttribute("aria-label")).toBe("한글(HWPX) 편집용");
  });
});

describe("대화상자 초점", () => {
  it("대화상자를 닫으면 초점이 연 버튼으로 돌아온다", async () => {
    await act(async () => root.render(createElement(DialogPage)));
    const opener = element<HTMLButtonElement>("button");
    opener.focus();
    await click(opener);
    expect(container.querySelector(".alert-dialog")).not.toBeNull();
    const cancel = [...container.querySelectorAll<HTMLButtonElement>(".alert-dialog button")].find((node) => node.textContent === "닫기");
    if (!cancel) throw new Error("Missing cancel button");
    await click(cancel);
    expect(container.querySelector(".alert-dialog")).toBeNull();
    expect(document.activeElement).toBe(opener);
  });

  it("Escape는 대화상자만 닫고 연 버튼으로 돌아가며, 바깥 서랍에는 키가 닿지 않는다", async () => {
    const surfaceKeys: string[] = [];
    await act(async () => root.render(createElement(DialogPage, { onSurfaceKey: (name) => surfaceKeys.push(name) })));
    const opener = element<HTMLButtonElement>("button");
    opener.focus();
    await click(opener);
    const dialog = element<HTMLDialogElement>(".alert-dialog");
    const cancel = [...dialog.querySelectorAll<HTMLButtonElement>("button")].find((node) => node.textContent === "닫기");
    if (!cancel) throw new Error("Missing cancel button");
    cancel.focus();
    const escapeKey = new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true });
    await act(async () => { cancel.dispatchEvent(escapeKey); });
    expect(escapeKey.defaultPrevented).toBe(true);
    expect(container.querySelector(".alert-dialog")).toBeNull();
    expect(element(".surface")).not.toBeNull();
    expect(surfaceKeys).toEqual([]);
    expect(document.activeElement).toBe(opener);
  });
});
