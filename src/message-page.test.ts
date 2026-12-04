import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NotFoundPage, ServerErrorPage } from "./MessagePage";
import { normalizePath } from "./router";

let root: Root;
let container: HTMLDivElement;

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

function element<T extends Element>(selector: string): T {
  const found = container.querySelector<T>(selector);
  if (!found) throw new Error(`Missing test element: ${selector}`);
  return found;
}

describe("404와 서버 오류 화면", () => {
  it("없는 주소는 작업공간으로 돌아가는 길만 보여 주고, 앱 셸은 그리지 않는다", async () => {
    await act(async () => root.render(createElement(NotFoundPage)));
    expect(element("h1").textContent).toBe("페이지를 찾을 수 없어요");
    expect(element(".message-body p").textContent).toContain("작업공간으로 돌아가");
    expect(element(".message-body button").textContent).toBe("작업공간으로");
    expect(container.querySelector(".saas-shell")).toBeNull();
    expect(element("main").getAttribute("tabindex")).toBe("-1");
  });

  it("서버에 닿지 않으면 다시 연결을 주 동작으로 두고, 서버가 준 이유를 함께 적는다", async () => {
    const onRetry = vi.fn();
    await act(async () => root.render(createElement(ServerErrorPage, { message: "서버에 연결하지 못했습니다.", onRetry })));
    expect(element("h1").textContent).toBe("서버에 연결할 수 없어요");
    expect(element(".message-body p").textContent).toContain("서버에 연결하지 못했습니다.");
    expect(element(".message-body p").textContent).toContain("계속되면 프로그램을 다시 시작해 주세요");
    await act(async () => element<HTMLButtonElement>(".message-body button").click());
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("주소의 끝 슬래시는 같은 페이지로 본다", () => {
    expect(normalizePath("/")).toBe("/");
    expect(normalizePath("/account/")).toBe("/account");
    expect(normalizePath("")).toBe("/");
    expect(normalizePath("/no-such-page")).toBe("/no-such-page");
  });
});
