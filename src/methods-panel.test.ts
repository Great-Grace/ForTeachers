import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { METHOD_FEEDBACK_DONE, MethodsPanel, roParticle } from "./MethodsPanel";
import { reportAssistDecision } from "./assistFeedback";
import { ApiError } from "./client";
import type { SolutionMethods } from "./client";

const api = vi.hoisted(() => ({ getSolutionMethods: vi.fn(), sendMethodFeedback: vi.fn(), sendFeedbackEvent: vi.fn() }));
vi.mock("./client", async (importOriginal) => ({ ...await importOriginal<typeof import("./client")>(), ...api }));

const methods: SolutionMethods = {
  selected: { id: "path-a", name: "경로 A", methods: [{ id: "m1", name: "판별식" }, { id: "m2", name: "근과 계수의 관계" }] },
  others: [
    { id: "path-b", name: "경로 B", verified: true, methods: [{ id: "m3", name: "인수분해" }] },
    { id: "path-c", name: "경로 C", verified: false, methods: [] },
  ],
};

let root: Root;
let container: HTMLDivElement;
const onToast = vi.fn();

function button(text: string): HTMLButtonElement {
  const found = [...container.querySelectorAll<HTMLButtonElement>("button")].find((node) => node.textContent?.trim() === text);
  if (!found) throw new Error(`Missing button: ${text}`);
  return found;
}
const settle = () => act(async () => { await Promise.resolve(); });
async function render(disabled = false) {
  await act(async () => root.render(createElement(MethodsPanel, {
    worksheetId: "ws-1", problemId: "p1", generationId: "run-1", disabled, onToast,
  })));
  await settle();
}

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  api.getSolutionMethods.mockResolvedValue(structuredClone(methods));
  api.sendMethodFeedback.mockResolvedValue({ version: 4 });
  api.sendFeedbackEvent.mockResolvedValue(undefined);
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

describe("풀이 방법 패널", () => {
  it("고른 풀이와 다른 후보를 보여 주고, 후보를 고르면 피드백을 보낸 뒤 토스트로 알린다", async () => {
    await render();
    expect(api.getSolutionMethods).toHaveBeenCalledWith("ws-1", "p1");
    expect(container.querySelector(".methods-chosen")?.textContent).toContain("판별식, 근과 계수의 관계로 풀었어요.");
    const paths = [...container.querySelectorAll(".methods-path")];
    expect(paths.map((row) => row.querySelector(".status-badge")?.textContent)).toEqual(["검산됨", "검토 필요"]);
    await act(async () => paths[0].querySelector("button")?.click());
    await settle();
    expect(api.sendMethodFeedback).toHaveBeenCalledWith("ws-1", "p1", { choice: "prefer", pathId: "path-b" });
    expect(onToast).toHaveBeenCalledWith(METHOD_FEEDBACK_DONE);
    // One pick per explanation: the buttons rest once the style has moved.
    expect(button("이 방법은 피하고 싶어요").disabled).toBe(true);
  });

  it("고른 풀이를 피하겠다고 하면 avoid를 보내고, 거부되면 그 자리에 이유를 남긴다", async () => {
    api.sendMethodFeedback.mockRejectedValueOnce(new ApiError("engine_unavailable", "지금은 반영할 수 없어요.", 503));
    await render();
    await act(async () => button("이 방법은 피하고 싶어요").click());
    await settle();
    expect(api.sendMethodFeedback).toHaveBeenCalledWith("ws-1", "p1", { choice: "avoid" });
    expect(container.querySelector(".methods-error")?.textContent).toBe("지금은 반영할 수 없어요.");
    expect(onToast).not.toHaveBeenCalled();
  });

  it("기록이 없으면 아무것도 그리지 않고, 잠긴 해설지에서는 버튼을 막는다", async () => {
    api.getSolutionMethods.mockResolvedValueOnce({ selected: null, others: [] });
    await render();
    expect(container.querySelector(".methods-panel")).toBeNull();
    api.getSolutionMethods.mockResolvedValueOnce(structuredClone(methods));
    await act(async () => root.unmount());
    root = createRoot(container);
    await render(true);
    expect([...container.querySelectorAll<HTMLButtonElement>(".methods-panel button")].every((node) => node.disabled)).toBe(true);
  });
});

describe("AI 제안 수락·거절 기록", () => {
  it("수락과 거절을 지시문과 함께 보내고, 실패해도 던지지 않는다", async () => {
    await reportAssistDecision("ws-1", "p1", "step-1", "더 짧게", true);
    expect(api.sendFeedbackEvent).toHaveBeenCalledWith({ worksheetId: "ws-1", problemId: "p1", kind: "assist_accepted", blockId: "step-1", instruction: "더 짧게" });
    api.sendFeedbackEvent.mockRejectedValueOnce(new ApiError("connection", "끊김", 0));
    await expect(reportAssistDecision("ws-1", "p1", "step-1", "더 쉽게", false)).resolves.toBeUndefined();
    expect(api.sendFeedbackEvent).toHaveBeenLastCalledWith(expect.objectContaining({ kind: "assist_rejected", instruction: "더 쉽게" }));
  });
});

describe("조사 로/으로", () => {
  it("받침과 ㄹ 받침을 가려 붙인다", () => {
    expect(roParticle("인수분해")).toBe("로");
    expect(roParticle("판별식")).toBe("으로");
    expect(roParticle("수 계산·대입·식 정리")).toBe("로");
    expect(roParticle("경우 나누기, 피타고라스 정리")).toBe("로");
    expect(roParticle("치환")).toBe("으로");
    expect(roParticle("세팅")).toBe("으로");
    expect(roParticle("기본 풀")).toBe("로");
    expect(roParticle("path-2")).toBe("로");
  });
});
