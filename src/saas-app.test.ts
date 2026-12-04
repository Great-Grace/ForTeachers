import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SaaSApp } from "./SaaSApp";
import { ApiError, newProblem } from "./saas";
import type { Worksheet } from "./saas";

const api = vi.hoisted(() => ({
  getSession: vi.fn(), getWorksheets: vi.fn(), getWorksheet: vi.fn(), saveWorksheet: vi.fn(),
  createWorksheet: vi.fn(),
  // The workspace asks who answers the model work; an API-key install is asked once and shows nothing.
  getAgentStatus: async () => ({ provider: "anthropic", connected: false, workers: [], waiting: 0, answering: 0 }),
}));
vi.mock("./saas", async (importOriginal) => ({
  ...await importOriginal<typeof import("./saas")>(), ...api,
}));

// jsdom ships no scrolling API; the workspace resets a stage's scroll position on mount and navigation.
Object.defineProperties(Element.prototype, {
  scrollTo: { configurable: true, writable: true, value: vi.fn() },
  scrollBy: { configurable: true, writable: true, value: vi.fn() },
});

let root: Root;
let container: HTMLDivElement;
let server: Worksheet;

function element<T extends Element>(selector: string): T {
  const found = container.querySelector<T>(selector);
  if (!found) throw new Error(`Missing test element: ${selector}`);
  return found;
}
async function click(selector: string) {
  await act(async () => element<HTMLButtonElement>(selector).click());
}
async function clickText(text: string) {
  const found = [...container.querySelectorAll("button")].find((item) => item.textContent?.trim() === text);
  if (!found) throw new Error(`Missing button: ${text}`);
  await act(async () => found.click());
}

beforeEach(async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  window.history.replaceState(null, "", "/");
  server = {
    id: "worksheet-1", title: "ORIGINAL_TITLE", revision: 1, frame: "standard", audience: "auto", source: null,
    // The frame step is reachable once the worksheet has a problem (DESIGN 5.7).
    problems: [{ ...newProblem(0, 1), id: "p1", number: "1", text: "1번 문제", confirmed: true }],
    updatedAt: "2026-10-13T00:00:00Z", jobId: null,
  };
  api.getSession.mockResolvedValue({
    user: { id: "local", email: "local" },
    capabilities: { generation: false, extraction: true, reason: null },
  });
  api.getWorksheets.mockImplementation(async () => ({
    worksheets: [{ id: server.id, title: server.title, problemCount: 1, updatedAt: server.updatedAt }],
  }));
  api.getWorksheet.mockImplementation(async () => structuredClone(server));
  api.saveWorksheet.mockImplementation(async (worksheet: Worksheet) => {
    if (worksheet.revision !== server.revision) throw new ApiError("revision_conflict", "Conflict", 409);
    server = { ...structuredClone(worksheet), revision: server.revision + 1 };
    return structuredClone(server);
  });
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => root.render(createElement(SaaSApp)));
  await click(".saved-work button");
  // An unsaved local edit on the first stage: the problem's text.
  const input = element<HTMLTextAreaElement>(".problem-review textarea");
  const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set;
  if (!setter) throw new Error("Native textarea setter is unavailable");
  await act(async () => {
    setter.call(input, "LOCAL_TEXT");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  // A different tab saves after this editor loaded the original revision.
  server = { ...server, title: "REMOTE_TITLE", revision: 2 };
  await click(".header-save");
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("저장 전 이탈 보호", () => {
  it("저장하지 않은 편집이 있으면 새로고침·닫기 전에 브라우저가 묻고, 편집을 버리면 묻지 않는다", async () => {
    const leave = () => {
      const event = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(event);
      return event.defaultPrevented;
    };
    expect(leave()).toBe(true);
    await click(".conflict-recovery > button");
    await clickText("최신 저장본 사용");
    expect(element<HTMLTextAreaElement>(".problem-review textarea").value).toBe("1번 문제");
    expect(leave()).toBe(false);
  });

  it("고쳤다가 저장본과 같은 내용으로 되돌리면 저장할 변경이 없는 상태로 돌아간다", async () => {
    await resolveToLatest();
    // The memo, unlike the problem text, has no side effect (changing the text also un-confirms the problem).
    await editField(".memo-block textarea", "잠깐 적은 메모");
    expect(element(".header-save").getAttribute("aria-disabled")).toBeNull();
    await editField(".memo-block textarea", "");
    expect(element(".header-save").getAttribute("aria-disabled")).toBe("true");
  });
});

describe("저장 충돌 복구", () => {
  it("최신본과 비교한 뒤 명시적으로 적용한 편집본을 새 버전에 저장한다", async () => {
    expect(element<HTMLTextAreaElement>(".problem-review textarea").value).toBe("LOCAL_TEXT");
    expect(api.saveWorksheet).toHaveBeenCalledTimes(1);
    const dialog = element(".conflict-dialog");
    expect(dialog.getAttribute("role")).toBe("dialog");
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    const label = dialog.getAttribute("aria-labelledby");
    expect(container.querySelector(`[id="${label}"]`)?.textContent).toBe("다른 창에서 저장한 내용이 있어요");
    await click(".conflict-recovery > button");
    expect(element(".conflict-comparison").textContent).toContain("ORIGINAL_TITLE");
    expect(element(".conflict-comparison").textContent).toContain("REMOTE_TITLE");
    expect(element(".conflict-comparison").textContent).toContain("LOCAL_TEXT");
    await clickText("내 편집본으로 계속");
    expect(api.saveWorksheet).toHaveBeenCalledTimes(1); // Reapplying is not an automatic overwrite.
    expect(server.title).toBe("REMOTE_TITLE");
    expect(element<HTMLTextAreaElement>(".problem-review textarea").value).toBe("LOCAL_TEXT");
    element<HTMLButtonElement>(".header-save").focus();
    await click(".header-save");
    expect(api.saveWorksheet.mock.calls[1][0]).toMatchObject({ revision: 2, title: "ORIGINAL_TITLE" });
    expect(server).toMatchObject({ revision: 3, title: "ORIGINAL_TITLE" });
    // The button becomes unavailable without dropping the keyboard user who just pressed it.
    expect(element(".header-save").getAttribute("aria-disabled")).toBe("true");
    expect(document.activeElement).toBe(element(".header-save"));
    await click(".header-save");
    expect(api.saveWorksheet).toHaveBeenCalledTimes(2);
    await click(".saved-work button");
    expect(element(".workspace-header h1").textContent).toBe(server.title);
  });

  it("최신본을 고르면 비교를 접고 최신 제목으로 작업을 이어 가며 저장은 하지 않는다", async () => {
    await click(".conflict-recovery > button");
    expect(element(".conflict-comparison").textContent).toContain("ORIGINAL_TITLE");
    expect(server.title).toBe("REMOTE_TITLE");
    expect(api.saveWorksheet).toHaveBeenCalledTimes(1);
    await clickText("최신 저장본 사용");
    expect(container.querySelector(".conflict-recovery")).toBeNull();
    expect(element<HTMLTextAreaElement>(".problem-review textarea").value).toBe("1번 문제");
    expect(api.saveWorksheet).toHaveBeenCalledTimes(1);
  });
});

describe("충돌을 나중에 정하기", () => {
  it("비교 없이 닫아도 편집본은 화면에 남고 저장은 되지 않으며, 다음 저장이 다시 묻는다", async () => {
    await clickText("나중에 정할게요 (내 편집본 유지)");
    expect(container.querySelector(".conflict-recovery")).toBeNull();
    expect(element<HTMLTextAreaElement>(".problem-review textarea").value).toBe("LOCAL_TEXT");
    expect(api.saveWorksheet).toHaveBeenCalledTimes(1);
    expect(element(".header-save").getAttribute("aria-disabled")).toBeNull();
    await click(".header-save");
    expect(api.saveWorksheet).toHaveBeenCalledTimes(2);
    expect(container.querySelector(".conflict-recovery")).not.toBeNull();
  });

  it("비교가 실패하면 오류가 대화 상자 안에 보이고, 닫는 길이 남아 있다", async () => {
    api.getWorksheet.mockRejectedValueOnce(new ApiError("internal_error", "요청을 처리하지 못했어요.", 500));
    await click(".conflict-recovery > button");
    expect(element(".conflict-dialog .notice").textContent).toContain("요청을 처리하지 못했어요.");
    expect(container.querySelector(".workspace-body > .notice")).toBeNull();
    await clickText("나중에 정할게요 (내 편집본 유지)");
    expect(container.querySelector(".conflict-recovery")).toBeNull();
    expect(element<HTMLTextAreaElement>(".problem-review textarea").value).toBe("LOCAL_TEXT");
  });
});

/** Takes the server's side of the save conflict, leaving the worksheet open and clean. */
async function resolveToLatest() {
  await click(".conflict-recovery > button");
  await clickText("최신 저장본 사용");
}
async function editField(selector: string, value: string) {
  const input = element<HTMLTextAreaElement>(selector);
  const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set;
  if (!setter) throw new Error("Native textarea setter is unavailable");
  await act(async () => {
    setter.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
const editProblemText = (value: string) => editField(".problem-review textarea", value);

describe("내 데이터로 나가기", () => {
  it("저장하지 않은 편집이 있으면 내 데이터로 가지 않고 먼저 저장하라고 알린다", async () => {
    await resolveToLatest();
    await editProblemText("새로 고친 문제");
    const account = [...container.querySelectorAll<HTMLButtonElement>("button")].find((item) => item.textContent?.trim() === "내 데이터");
    account?.focus();
    await clickText("내 데이터");
    expect(window.location.pathname).toBe("/");
    expect(container.textContent).toContain("다른 작업을 열기 전에 현재 수정 내용을 저장해 주세요.");
    expect(element<HTMLTextAreaElement>(".problem-review textarea").value).toBe("새로 고친 문제");
    // The notice answers a click made in the sidebar: the keyboard lands on it so it cannot be missed.
    expect(document.activeElement).toBe(element(".workspace-body > .notice"));
    // 닫기 removes the notice; the keyboard goes back to the button that raised it, not to the page body.
    await clickText("닫기");
    expect(container.querySelector(".workspace-body > .notice")).toBeNull();
    expect(document.activeElement).toBe(account);
  });

  it("저장한 상태에서는 내 데이터 페이지로 이동하고, 로그인·로그아웃은 어디에도 없다", async () => {
    await resolveToLatest();
    await clickText("내 데이터");
    expect(window.location.pathname).toBe("/account");
    expect(container.querySelector(".workspace-header h1")?.textContent).toBe("내 데이터");
    expect(container.textContent).toContain("내 데이터 내려받기");
    expect([...container.querySelectorAll("button")].some((item) => /로그아웃|로그인/.test(item.textContent ?? ""))).toBe(false);
  });
});

describe("단계 이동", () => {
  it("단계를 바꾸면 새 단계의 제목으로 초점이 옮겨 간다", async () => {
    await resolveToLatest();
    await clickText("해설지 양식 선택");
    const heading = container.querySelector<HTMLElement>(".frame-section h2");
    expect(heading?.textContent).toBe("해설지 양식");
    expect(document.activeElement).toBe(heading);
  });
});

describe("주소와 화면 동기화", () => {
  it("뒤로 가기로 주소에서 해설지가 빠져도 열린 해설지를 주소에 다시 쓴다", async () => {
    await resolveToLatest();
    expect(window.location.search).toBe("?worksheet=worksheet-1");
    window.history.replaceState(null, "", "/");
    await act(async () => { window.dispatchEvent(new PopStateEvent("popstate")); });
    expect(window.location.search).toBe("?worksheet=worksheet-1");
    expect(element(".workspace-header h1").textContent).toBe(server.title);
  });

  it("주소로 해설지를 여는 동안 빈 작업공간 대신 여는 중 상태를 보여 준다", async () => {
    await act(async () => root.unmount());
    container.remove();
    window.history.replaceState(null, "", "/?worksheet=worksheet-1");
    let release: (value: Worksheet) => void = () => undefined;
    api.getWorksheet.mockImplementationOnce(() => new Promise<Worksheet>((resolve) => { release = resolve; }));
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
    await act(async () => root.render(createElement(SaaSApp)));
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
    expect(container.querySelector(".workspace-opening")).not.toBeNull();
    expect(container.querySelector(".upload-well")).toBeNull();

    await act(async () => { release(structuredClone(server)); await Promise.resolve(); });
    expect(container.querySelector(".workspace-opening")).toBeNull();
    expect(element(".workspace-header h1").textContent).toBe(server.title);
  });
});

describe("새 해설지 만들기", () => {
  // QA 2026-11-08: the button made a 0-problem worksheet at once; the worksheet now waits for a start choice.
  it("시작 방법만 보여 주고 해설지는 만들지 않으며, 고른 뒤에야 날짜 제목으로 만든다", async () => {
    await resolveToLatest();
    const today = new Date();
    api.createWorksheet.mockImplementation(async (title: string) => ({ ...structuredClone(server), id: "worksheet-2", title, revision: 1, problems: [] }));
    await clickText("새 해설지 만들기");
    expect(api.createWorksheet).not.toHaveBeenCalled();
    expect(element(".workspace-header h1").textContent).toBe("내 해설지");
    expect(window.location.search).toBe("");
    const well = element(".workspace-empty");
    expect(well.textContent).toContain("새 문제지를 올려 주세요");
    for (const choice of ["파일 선택", "문제를 직접 입력할게요", "예제 문제지로 해 볼게요"]) expect(well.textContent).toContain(choice);
    // The keyboard follows the view to its heading instead of staying behind on the sidebar.
    expect(document.activeElement).toBe(element(".workspace-empty h2"));
    await clickText("문제를 직접 입력할게요");
    expect(api.createWorksheet).toHaveBeenCalledWith(`${today.getMonth() + 1}월 ${today.getDate()}일 해설지`);
    expect(window.location.search).toBe("?worksheet=worksheet-2");
  });
});

describe("저장 실패", () => {
  it("서버가 거절한 이유를 알림으로 보이고 편집은 화면에 그대로 둔다", async () => {
    await resolveToLatest();
    await editField(".memo-block textarea", "저장 전 메모");
    api.saveWorksheet.mockRejectedValueOnce(new ApiError("storage_failed", "저장하지 못했어요. 다시 시도해 주세요.", 500));
    await click(".header-save");
    expect(element(".workspace-body > .notice.error").textContent).toContain("저장하지 못했어요. 다시 시도해 주세요.");
    expect(container.querySelector("dialog")).toBeNull();
    expect(element<HTMLTextAreaElement>(".memo-block textarea").value).toBe("저장 전 메모");

    await click(".header-save");
    expect(server.problems[0].memo).toBe("저장 전 메모");
  });
});
