import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BlockAssist } from "./BlockAssist";
import type { BlockProposal, DocBlock } from "./harness-contracts";
import { ApiError } from "./client";

const block: DocBlock = {
  id: "step-1", kind: "step", edition: "both", heading: "상수항을 이항한다.", body: "양변에서 2를 빼면 $x=2$이다.",
  latex: null, stepRef: null, category: null, edited: false, locked: false, diagram: null,
};

let root: Root;
let container: HTMLDivElement;

async function render(onRequest: (instruction: string) => Promise<BlockProposal>, unavailableReason: string | null = null) {
  await act(async () => root.render(createElement(BlockAssist, {
    block, disabled: false, unavailableReason, onRequest, onAccept: vi.fn(), onClose: vi.fn(),
  })));
}

async function ask() {
  const field = container.querySelector("textarea");
  if (!field) throw new Error("Missing instruction field");
  const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set;
  await act(async () => {
    setter?.call(field, "더 쉽게");
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
  const buttons = [...container.querySelectorAll<HTMLButtonElement>("button")];
  const submit = buttons.find((button) => button.textContent?.includes("제안 받기"));
  if (!submit) throw new Error("Missing request button");
  await act(async () => submit.click());
}

beforeEach(async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div");
  container.innerHTML = '<section class="solution-block"><div class="block-head">'
    + '<span class="block-toolbar"><button type="button" aria-expanded="true">AI</button></span></div>'
    + '<div class="mount"></div></section>';
  document.body.appendChild(container);
  root = createRoot(container.querySelector(".mount") as HTMLElement);
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("블록 AI 제안", () => {
  it("트리거가 화면 아래에 있어도 패널을 화면 안쪽으로 뒤집어 놓는다", async () => {
    // Given: a 768px-tall viewport and the trigger near its bottom edge
    vi.stubGlobal("matchMedia", () => ({ matches: true, media: "", onchange: null, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {}, dispatchEvent: () => false }));
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      const rect = this.getAttribute("aria-expanded") === "true"
        ? { x: 900, y: 660, width: 32, height: 32, top: 660, right: 932, bottom: 692, left: 900 }
        : { x: 0, y: 0, width: 0, height: 0, top: 0, right: 0, bottom: 0, left: 0 };
      return { ...rect, toJSON: () => rect } as DOMRect;
    });
    // When
    await render(async () => { throw new ApiError("unused", "쓰지 않는 응답"); });
    // Then: the panel sits above the trigger and its scroll stays inside the viewport
    const panel = container.querySelector<HTMLElement>(".block-assist");
    expect(panel?.style.position).toBe("fixed");
    const top = Number.parseFloat(panel?.style.top ?? "");
    const maxHeight = Number.parseFloat(panel?.style.maxBlockSize ?? "");
    expect(top).toBeGreaterThanOrEqual(0);
    expect(top + maxHeight).toBeLessThanOrEqual(window.innerHeight);
  });

  it("열면 지시문 칸으로, 닫으면 연 버튼으로 포커스가 간다", async () => {
    const trigger = container.querySelector<HTMLButtonElement>("[aria-expanded]");
    trigger?.focus();
    await render(async () => { throw new ApiError("unused", "쓰지 않는 응답"); });
    expect(document.activeElement).toBe(container.querySelector("textarea"));
    await act(async () => root.render(null));
    expect(document.activeElement).toBe(trigger);
  });

  it("지시문 칸이 비활성이면 닫기 버튼이 포커스를 받아 Tab이 패널을 건너뛰지 않는다", async () => {
    await render(async () => { throw new ApiError("unused", "쓰지 않는 응답"); }, "저장한 뒤 AI 제안을 받을 수 있어요.");
    expect(document.activeElement).toBe(container.querySelector(".block-assist button"));
  });

  it("제안을 거절하면 패널은 열린 채 포커스가 지시문 칸으로 돌아간다", async () => {
    await render(async () => ({ blockId: "step-1", heading: null, body: "양변에서 2를 빼면 $x=2$예요." }));
    await ask();
    const reject = [...container.querySelectorAll<HTMLButtonElement>("button")].find((button) => button.textContent === "거절");
    if (!reject) throw new Error("Missing reject button");
    reject.focus();
    await act(async () => reject.click());
    expect(container.querySelector(".assist-proposal")).toBeNull();
    expect(container.querySelector(".block-assist")).not.toBeNull();
    expect(document.activeElement).toBe(container.querySelector("textarea"));
  });

  it("제안 적용과 거절은 그 제안을 만든 지시문과 함께 알리고, 패널을 그냥 닫으면 알리지 않는다", async () => {
    const onDecide = vi.fn();
    const onClose = vi.fn();
    await act(async () => root.render(createElement(BlockAssist, {
      block, disabled: false, unavailableReason: null, onAccept: vi.fn(), onClose, onDecide,
      onRequest: async () => ({ blockId: "step-1", heading: null, body: "양변에서 2를 빼면 $x=2$예요." }),
    })));
    await ask();
    const reject = [...container.querySelectorAll<HTMLButtonElement>("button")].find((button) => button.textContent === "거절");
    await act(async () => reject?.click());
    expect(onDecide).toHaveBeenCalledWith(false, "더 쉽게");
    await ask();
    const accept = [...container.querySelectorAll<HTMLButtonElement>("button")].find((button) => button.textContent === "제안 적용");
    await act(async () => accept?.click());
    expect(onDecide).toHaveBeenCalledWith(true, "더 쉽게");
    expect(onDecide).toHaveBeenCalledTimes(2);
    const close = container.querySelector<HTMLButtonElement>('[aria-label="AI 제안 닫기"]');
    await act(async () => close?.click());
    expect(onDecide).toHaveBeenCalledTimes(2);
  });

  it("80초를 넘겨 멈춘 제안은 서버의 안내 문장을 그대로 보여 준다", async () => {
    await render(async () => {
      throw new ApiError("revision_timeout", "AI 수정 제안이 오래 걸려 멈추었어요. 잠시 후 다시 시도해 주세요.", 504);
    });
    await ask();
    expect(container.querySelector(".assist-error")?.textContent).toBe(
      "AI 수정 제안이 오래 걸려 멈추었어요. 잠시 후 다시 시도해 주세요.");
    expect(container.querySelector(".assist-proposal")).toBeNull();
  });
});
