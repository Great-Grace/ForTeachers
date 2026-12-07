import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { ApiError } from "./client";

const api = vi.hoisted(() => ({
  getSession: vi.fn(), getWorksheets: vi.fn(), getStyle: vi.fn(),
  // The workspace asks who answers the model work; an API-key install is asked once and shows nothing.
  getAgentStatus: async () => ({ provider: "anthropic", connected: false, workers: [], waiting: 0, answering: 0 }),
}));
vi.mock("./client", async (importOriginal) => ({ ...await importOriginal<typeof import("./client")>(), ...api }));

Object.defineProperties(Element.prototype, {
  scrollTo: { configurable: true, writable: true, value: vi.fn() },
  scrollBy: { configurable: true, writable: true, value: vi.fn() },
});

let root: Root;
let container: HTMLDivElement;

async function open(path: string) {
  window.history.replaceState(null, "", path);
  root = createRoot(container);
  await act(async () => root.render(createElement(App)));
  await act(async () => { await Promise.resolve(); });
}

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  api.getSession.mockResolvedValue({ user: { id: "local", email: "local" }, capabilities: { generation: false, extraction: true, reason: null } });
  api.getWorksheets.mockResolvedValue({ worksheets: [] });
  api.getStyle.mockResolvedValue({
    policy: { version: 1, granularity: "normal", emphasis: [], instructions: "", methods: {} },
    methodCatalog: [], versions: [{ version: 1, createdAt: "2026-11-01T00:00:00Z", source: "initial" }], proposals: [], styleRules: [],
  });
  container = document.createElement("div");
  document.body.appendChild(container);
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  window.history.replaceState(null, "", "/");
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("/style 주소", () => {
  it("앱 셸 안에 내 해설 스타일 페이지를 열고, 메뉴에서 지금 페이지로 표시한다", async () => {
    await open("/style");
    expect(container.querySelector(".app-shell")).not.toBeNull();
    expect(container.querySelector(".workspace-header h1")?.textContent).toBe("내 해설 스타일");
    expect(document.title).toBe("내 해설 스타일 - ForTeachers");
    expect(api.getStyle).toHaveBeenCalledTimes(1);
    expect(container.querySelector(".style-page")).not.toBeNull();
    const nav = [...container.querySelectorAll<HTMLButtonElement>(".nav-footer button")];
    expect(nav.find((node) => node.textContent === "내 해설 스타일")?.getAttribute("aria-current")).toBe("page");
  });

  it("모르는 주소는 여전히 없는 페이지로 답한다", async () => {
    await open("/styles");
    expect(container.querySelector(".app-shell")).toBeNull();
    expect(container.querySelector("h1")?.textContent).toBe("페이지를 찾을 수 없어요");
  });

  it("옛 /account 주소도 없는 페이지로 답한다", async () => {
    await open("/account");
    expect(container.querySelector(".app-shell")).toBeNull();
    expect(container.querySelector("h1")?.textContent).toBe("페이지를 찾을 수 없어요");
  });

  it("서버에 닿지 못하면 로그인 화면 없이 다시 연결을 권하고, 연결되면 작업공간을 연다", async () => {
    api.getSession.mockRejectedValueOnce(new ApiError("connection", "서버에 연결하지 못했어요."));
    await open("/");
    expect(container.querySelector("h1")?.textContent).toBe("서버에 연결할 수 없어요");
    expect(container.querySelector("input")).toBeNull();
    const retry = [...container.querySelectorAll("button")].find((node) => node.textContent === "다시 연결");
    await act(async () => retry?.click());
    await act(async () => { await Promise.resolve(); });
    expect(container.querySelector(".app-shell")).not.toBeNull();
  });
});
