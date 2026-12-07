import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { StylePage } from "./StylePage";
import { ApiError } from "./client";
import type { Style } from "./client";

const api = vi.hoisted(() => ({
  getStyle: vi.fn(), saveStyle: vi.fn(), rollbackStyle: vi.fn(), approveStyleProposal: vi.fn(), dismissStyleProposal: vi.fn(),
}));
vi.mock("./client", async (importOriginal) => ({ ...await importOriginal<typeof import("./client")>(), ...api }));

const style: Style = {
  policy: { version: 3, granularity: "normal", emphasis: ["단위 확인"], instructions: "", methods: { "quad-discriminant": "prefer" } },
  methodCatalog: [
    { id: "quad-discriminant", name: "판별식", hint: "근의 개수" },
    { id: "quad-factor", name: "인수분해", hint: "" },
    { id: "quad-complete", name: "완전제곱식", hint: "" },
  ],
  versions: [
    { version: 3, createdAt: "2026-11-03T01:00:00Z", source: "method" },
    { version: 2, createdAt: "2026-11-02T01:00:00Z", source: "settings" },
    { version: 1, createdAt: "2026-11-01T01:00:00Z", source: "initial" },
  ],
  proposals: [{ id: "prop-1", kind: "granularity", title: "설명을 더 간단히 할까요?", detail: "최근 고친 해설이 짧아졌어요.", target: "coarse", evidence: [] }],
  styleRules: [],
};

let root: Root;
let container: HTMLDivElement;

function element<T extends Element>(selector: string): T {
  const found = container.querySelector<T>(selector);
  if (!found) throw new Error(`Missing test element: ${selector}`);
  return found;
}
function button(text: string, within: ParentNode = container): HTMLButtonElement {
  const found = [...within.querySelectorAll<HTMLButtonElement>("button")].find((node) => node.textContent?.trim() === text);
  if (!found) throw new Error(`Missing button: ${text}`);
  return found;
}
async function type(target: HTMLInputElement | HTMLTextAreaElement, value: string) {
  const proto = target instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
  if (!setter) throw new Error("Native setter is unavailable");
  await act(async () => { setter.call(target, value); target.dispatchEvent(new Event("input", { bubbles: true })); });
}
async function click(target: Element) {
  await act(async () => (target as HTMLElement).click());
}
const settle = () => act(async () => { await Promise.resolve(); });

beforeEach(async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  api.getStyle.mockResolvedValue(structuredClone(style));
  api.saveStyle.mockImplementation(async (input) => ({ ...structuredClone(style), policy: { ...input, version: input.expectedVersion + 1 } }));
  api.rollbackStyle.mockResolvedValue({
    ...structuredClone(style), policy: { ...style.policy, version: 4 },
    versions: [{ version: 4, createdAt: "2026-11-03T02:00:00Z", source: "rollback" }, ...style.versions],
  });
  api.approveStyleProposal.mockResolvedValue({ ...structuredClone(style), policy: { ...style.policy, version: 4, granularity: "coarse" }, proposals: [] });
  api.dismissStyleProposal.mockResolvedValue({ ...structuredClone(style), proposals: [] });
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => root.render(createElement(StylePage, { focusPage: false })));
  await settle();
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("내 해설 스타일 페이지", () => {
  it("불러온 스타일을 정해진 차례의 구역으로 보여 주고, 고른 풀이 방법을 먼저 둔다", () => {
    expect([...container.querySelectorAll("h2")].map((node) => node.textContent))
      .toEqual(["설명 세밀도", "강조할 점", "지시문", "풀이 방법 선호", "저장", "제안", "판본 기록"]);
    expect(element<HTMLInputElement>('.segmented[aria-label="설명 세밀도"] input:checked').parentElement?.textContent).toBe("보통");
    expect([...container.querySelectorAll(".style-chip span")].map((node) => node.textContent)).toEqual(["단위 확인"]);
    // Only the chosen method is listed until the teacher searches or opens the whole catalog.
    expect([...container.querySelectorAll(".style-method strong")].map((node) => node.textContent)).toEqual(["판별식"]);
    expect(button("모든 방법 보기 (2개)")).toBeTruthy();
    // Versions newest first with a source word; the current one has no rollback button.
    const rows = [...container.querySelectorAll(".style-version")];
    expect(rows.map((row) => row.querySelector("strong")?.textContent)).toEqual(["3판", "2판", "1판"]);
    expect(rows[0].textContent).toContain("풀이 방법 피드백");
    expect(rows[0].querySelector("button")).toBeNull();
    expect(rows[2].textContent).toContain("처음");
  });

  it("강조할 점은 8개까지, 지시문은 500자까지만 받는다", async () => {
    const input = element<HTMLInputElement>("#style-emphasis-input");
    expect(input.maxLength).toBe(20);
    for (const item of ["둘", "셋", "넷", "다섯", "여섯", "일곱", "여덟"]) {
      await type(input, item);
      await click(button("추가"));
    }
    expect(container.querySelectorAll(".style-chip")).toHaveLength(8);
    expect(element("#style-emphasis-count").textContent).toContain("8 / 8개");
    expect(input.disabled).toBe(true);
    expect(button("추가").disabled).toBe(true);
    // A chip's own button takes it out again.
    await click(element('.style-chip button[aria-label="둘 빼기"]'));
    expect(container.querySelectorAll(".style-chip")).toHaveLength(7);
    expect(input.disabled).toBe(false);
    const textarea = element<HTMLTextAreaElement>("#style-instructions-input");
    expect(textarea.maxLength).toBe(500);
    await type(textarea, "이유를 먼저");
    expect(element("#style-instructions-count").textContent).toBe("6 / 500자");
  });

  it("저장은 보고 있던 판본 번호와 함께 설정 전체를 보내고, 다음 해설부터 적용된다고 알린다", async () => {
    const fine = [...container.querySelectorAll<HTMLInputElement>('.segmented[aria-label="설명 세밀도"] input')][2];
    await click(fine);
    await type(element<HTMLInputElement>("#style-method-search"), "인수");
    expect([...container.querySelectorAll(".style-method strong")].map((node) => node.textContent)).toEqual(["인수분해"]);
    const avoid = [...container.querySelectorAll<HTMLInputElement>('.segmented[aria-label="인수분해 선호"] input')][2];
    await click(avoid);
    await click(button("스타일 저장"));
    await settle();
    expect(api.saveStyle).toHaveBeenCalledWith({
      expectedVersion: 3, granularity: "fine", emphasis: ["단위 확인"], instructions: "",
      methods: { "quad-discriminant": "prefer", "quad-factor": "avoid" },
    });
    expect(element(".account-saved").textContent).toContain("다음에 만드는 해설부터");
    expect(element(".style-version strong").textContent).toBe("3판");
  });

  it("다른 탭이 먼저 바꿨으면(409) 설명과 함께 다시 불러오기를 권하고, 되돌리기는 확인을 거친다", async () => {
    api.saveStyle.mockRejectedValueOnce(new ApiError("revision_conflict", "Conflict", 409));
    await click(button("스타일 저장"));
    await settle();
    const notice = element(".notice.error");
    expect(notice.textContent).toContain("다른 탭이나 기기에서");
    expect(button("스타일 저장").disabled).toBe(true);
    api.getStyle.mockResolvedValueOnce({ ...structuredClone(style), policy: { ...style.policy, version: 5 } });
    await click(button("다시 불러오기", notice));
    await settle();
    expect(container.querySelector(".notice.error")).toBeNull();
    expect(element(".style-version strong").textContent).toBe("3판");

    await click(button("이 판본으로 되돌리기", [...container.querySelectorAll(".style-version")][1]));
    expect(element(".alert-dialog").textContent).toContain("2판으로 되돌릴까요?");
    expect(api.rollbackStyle).not.toHaveBeenCalled();
    await click(button("이 판본으로 되돌리기", element(".alert-dialog")));
    await settle();
    expect(api.rollbackStyle).toHaveBeenCalledWith(2);
    expect(element(".toast").textContent).toContain("2판으로 되돌렸어요");
    expect(element(".style-version strong").textContent).toBe("4판");
  });

  it("제안은 반영하거나 넘길 수 있고, 반영하면 설정이 새 응답을 따른다", async () => {
    const card = element(".style-proposal");
    expect(card.textContent).toContain("설명을 더 간단히 할까요?");
    await click(button("반영", card));
    await settle();
    expect(api.approveStyleProposal).toHaveBeenCalledWith("prop-1");
    expect(container.querySelector(".style-proposal")).toBeNull();
    expect(element<HTMLInputElement>('.segmented[aria-label="설명 세밀도"] input:checked').parentElement?.textContent).toBe("간단히");
    expect(element(".toast").textContent).toContain("제안을 반영했어요");
  });

  it("문장 규칙 제안은 고치신 문장을 보여 주고, 반영하면 적용 중인 규칙에 오른다", async () => {
    await act(async () => root.unmount());
    const proposal = {
      id: "style:3:register:\"hamnida\"", kind: "style", title: "해설 문체를 -습니다체로 바꿔 볼까요?",
      detail: "최근 문장 끝을 고친 5건 대부분이 -습니다체였어요.", target: "\"hamnida\"", feature: "register",
      evidence: [{ before: "양변에서 3을 뺀다.", after: "양변에서 3을 뺍니다." }],
    };
    api.getStyle.mockResolvedValueOnce({ ...structuredClone(style), proposals: [proposal] });
    api.approveStyleProposal.mockResolvedValueOnce({ ...structuredClone(style), proposals: [], styleRules: ["문체: -습니다체"] });
    root = createRoot(container);
    await act(async () => root.render(createElement(StylePage, { focusPage: false })));
    await settle();
    expect(container.querySelector(".style-rules")).toBeNull();
    const pair = element('.style-evidence[aria-label="고치신 문장"] li');
    expect(pair.querySelector(".style-evidence-before")?.textContent).toBe("양변에서 3을 뺀다.");
    expect(pair.querySelector(".style-evidence-after")?.textContent).toBe("양변에서 3을 뺍니다.");
    await click(button("반영", element(".style-proposal")));
    await settle();
    expect(api.approveStyleProposal).toHaveBeenCalledWith(proposal.id);
    expect([...container.querySelectorAll(".style-rules li")].map((node) => node.textContent)).toEqual(["문체: -습니다체"]);
  });

  it("불러오지 못하면 그 사실만 알린다", async () => {
    await act(async () => root.unmount());
    api.getStyle.mockRejectedValueOnce(new ApiError("connection", "서버에 연결하지 못했어요.", 0));
    root = createRoot(container);
    await act(async () => root.render(createElement(StylePage, { focusPage: false })));
    await settle();
    expect(element(".notice.error").textContent).toContain("불러오지 못했어요");
    expect(container.querySelector("h2")).toBeNull();
  });
});
