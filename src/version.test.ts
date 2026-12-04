import { act, createElement, useState } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

/* The build id is a compile-time define; these tests set it before the modules load, so the real watcher runs as
   it does in a build. The served id comes from a stubbed fetch. */
type VersionModule = typeof import("./version");
type NoticeModule = typeof import("./NewVersionNotice");
let version: VersionModule;
let notice: NoticeModule;

const served = vi.fn<(input: string | URL | Request, init?: RequestInit) => Promise<Response>>();
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
function visibility(state: "visible" | "hidden") {
  Object.defineProperty(document, "visibilityState", { value: state, configurable: true });
  document.dispatchEvent(new Event("visibilitychange"));
}

beforeAll(async () => {
  vi.stubGlobal("__BUILD_ID__", "build-a");
  vi.resetModules();
  version = await import("./version");
  notice = await import("./NewVersionNotice");
});
beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("fetch", served);
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.stubGlobal("__BUILD_ID__", "build-a");
});

describe("새 버전 확인", () => {
  it("빌드 id가 들어갔고, 탭이 다시 보일 때 version.json을 읽어 다른 id면 한 번 알린다", async () => {
    expect(version.BUILD_ID).toBe("build-a");
    served.mockResolvedValue(json({ buildId: "build-b" }));
    const onNew = vi.fn();
    const stop = version.watchVersion(onNew);
    expect(served).not.toHaveBeenCalled();  // the tab just loaded this build: nothing to compare yet
    visibility("hidden");
    visibility("visible");
    await vi.advanceTimersByTimeAsync(0);
    expect(served).toHaveBeenCalledTimes(1);
    expect(served.mock.calls[0][0]).toBe("/version.json");
    expect(onNew).toHaveBeenCalledWith("build-b");
    // Once is enough: the notice stays until the reload, no further checks.
    visibility("hidden");
    visibility("visible");
    await vi.advanceTimersByTimeAsync(version.CHECK_INTERVAL_MS * 2);
    expect(served).toHaveBeenCalledTimes(1);
    expect(onNew).toHaveBeenCalledTimes(1);
    stop();
  });

  it("보이는 동안 10분마다 확인하고, 더 자주는 하지 않으며, 숨겨진 동안은 확인하지 않는다", async () => {
    served.mockResolvedValue(json({ buildId: "build-a" }));
    const onNew = vi.fn();
    const stop = version.watchVersion(onNew);
    await vi.advanceTimersByTimeAsync(version.CHECK_INTERVAL_MS - 1000);
    expect(served).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1000);
    expect(served).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(version.CHECK_INTERVAL_MS);
    expect(served).toHaveBeenCalledTimes(2);
    visibility("hidden");
    await vi.advanceTimersByTimeAsync(version.CHECK_INTERVAL_MS * 3);
    expect(served).toHaveBeenCalledTimes(2);
    visibility("visible");  // coming back checks at once, then the interval runs again
    await vi.advanceTimersByTimeAsync(0);
    expect(served).toHaveBeenCalledTimes(3);
    await vi.advanceTimersByTimeAsync(version.CHECK_INTERVAL_MS);
    expect(served).toHaveBeenCalledTimes(4);
    expect(onNew).not.toHaveBeenCalled();  // same id every time
    stop();
    await vi.advanceTimersByTimeAsync(version.CHECK_INTERVAL_MS * 2);
    expect(served).toHaveBeenCalledTimes(4);
  });

  it("version.json이 없거나(404) JSON이 아니거나 네트워크가 끊겨도 조용하다", async () => {
    const onNew = vi.fn();
    const stop = version.watchVersion(onNew);
    served.mockResolvedValueOnce(new Response("not found", { status: 404 }));
    visibility("visible");
    await vi.advanceTimersByTimeAsync(0);
    served.mockResolvedValueOnce(new Response("<!doctype html><title>x</title>", { status: 200 }));
    visibility("visible");
    await vi.advanceTimersByTimeAsync(0);
    served.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    visibility("visible");
    await vi.advanceTimersByTimeAsync(0);
    served.mockResolvedValueOnce(json({ version: 3 }));  // no buildId field
    visibility("visible");
    await vi.advanceTimersByTimeAsync(0);
    expect(served).toHaveBeenCalledTimes(4);
    expect(onNew).not.toHaveBeenCalled();
    stop();
  });

  it("빌드 id가 없는 실행(개발 서버·테스트)은 아무것도 묻지 않는다", async () => {
    const onNew = vi.fn();
    const stop = version.watchVersion(onNew, { buildId: "" });
    visibility("visible");
    await vi.advanceTimersByTimeAsync(version.CHECK_INTERVAL_MS * 2);
    expect(served).not.toHaveBeenCalled();
    expect(onNew).not.toHaveBeenCalled();
    stop();
  });
});

describe("새 버전 알림", () => {
  let root: Root;
  let container: HTMLDivElement;
  const reload = vi.fn();
  const save = vi.fn<() => Promise<boolean>>();
  let dirty = true;
  let dirtyStart = true;
  let setDirty: (next: boolean) => void = () => undefined;

  // The parent that owns `dirty`, as the app does: the notice only reads it and asks for a save.
  function Harness() {
    const [isDirty, set] = useState(dirtyStart);
    dirty = isDirty;
    setDirty = set;
    return createElement(notice.NewVersionNotice, { dirty: isDirty, save, reload });
  }

  beforeEach(() => {
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });
  afterEach(async () => {
    await act(async () => root.unmount());
    container.remove();
    reload.mockReset();
    save.mockReset();
  });

  async function mount(startDirty: boolean) {
    dirtyStart = startDirty;
    await act(async () => root.render(createElement(Harness)));
    expect(container.querySelector(".notice")).toBeNull();  // nothing until a new id is seen
    served.mockResolvedValue(json({ buildId: "build-b" }));
    await act(async () => { visibility("visible"); await vi.advanceTimersByTimeAsync(0); });
    const box = container.querySelector<HTMLElement>(".notice.info");
    if (!box) throw new Error("the notice did not appear");
    return box;
  }
  const button = () => {
    const found = container.querySelector<HTMLButtonElement>(".notice button");
    if (!found) throw new Error("no button in the notice");
    return found;
  };

  it("저장할 것이 없으면 '새로고침' 하나로 바로 새로고침하고, 알림은 role=status다", async () => {
    const box = await mount(false);
    expect(box.getAttribute("role")).toBe("status");
    expect(box.textContent).toContain(notice.NEW_VERSION);
    expect(button().textContent).toBe(notice.RELOAD);
    await act(async () => button().click());
    expect(save).not.toHaveBeenCalled();
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("저장하지 않은 변경이 있으면 '저장하고 새로고침'이 먼저 저장하고, 저장된 뒤에 새로고침한다", async () => {
    await mount(true);
    expect(button().textContent).toBe(notice.SAVE_AND_RELOAD);
    let release: (ok: boolean) => void = () => undefined;
    save.mockImplementation(() => new Promise<boolean>((done) => { release = done; }));
    await act(async () => button().click());
    expect(save).toHaveBeenCalledTimes(1);
    expect(reload).not.toHaveBeenCalled();
    expect(button().disabled).toBe(true);  // one press, one save
    // The save lands: the app marks the work clean, and only then does the page reload.
    await act(async () => { release(true); });
    expect(reload).not.toHaveBeenCalled();  // still dirty on screen
    await act(async () => setDirty(false));
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("저장이 실패하면 새로고침하지 않고 그렇다고 말하며, 다시 누를 수 있다", async () => {
    await mount(true);
    save.mockResolvedValue(false);
    await act(async () => button().click());
    expect(save).toHaveBeenCalledTimes(1);
    expect(reload).not.toHaveBeenCalled();
    expect(container.querySelector(".notice")?.textContent).toContain(notice.SAVE_FAILED);
    expect(button().disabled).toBe(false);
    expect(button().textContent).toBe(notice.SAVE_AND_RELOAD);
    expect(dirty).toBe(true);
  });
});
