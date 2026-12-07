import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AccountPage } from "./AccountPage";
import { ApiError } from "./client";

const api = vi.hoisted(() => ({ downloadAccountData: vi.fn() }));
vi.mock("./client", async (importOriginal) => ({ ...await importOriginal<typeof import("./client")>(), ...api }));

let root: Root;
let container: HTMLDivElement;

function exportButton(): HTMLButtonElement {
  const found = [...container.querySelectorAll("button")].find((node) => node.textContent?.includes("ZIP 파일 내려받기"));
  if (!found) throw new Error("Missing export button");
  return found;
}
async function click(target: Element) {
  await act(async () => (target as HTMLElement).click());
}

beforeEach(async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  api.downloadAccountData.mockResolvedValue(undefined);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => root.render(createElement(AccountPage)));
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("내 데이터 페이지", () => {
  it("내려받기 하나만 있고 계정·비밀번호·동의·삭제는 없다", () => {
    expect([...container.querySelectorAll("h2")].map((node) => node.textContent)).toEqual(["내 데이터 내려받기"]);
    expect(container.querySelector("input")).toBeNull();
  });

  it("내 데이터는 ZIP이 도착한 뒤에 알린다", async () => {
    await click(exportButton());
    expect(api.downloadAccountData).toHaveBeenCalledTimes(1);
    expect(container.querySelector(".toast")?.textContent).toContain("내 데이터 ZIP을 내려받았어요.");
  });

  it("ZIP을 만들지 못하면 서버가 말한 이유를 알린다", async () => {
    api.downloadAccountData.mockRejectedValueOnce(new ApiError("export_failed", "내 데이터를 만들지 못했어요."));
    await click(exportButton());
    expect(container.querySelector(".toast")?.textContent).toContain("내 데이터를 만들지 못했어요.");
  });
});
