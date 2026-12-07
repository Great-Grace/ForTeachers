import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Job } from "./client";
import { JobProgress } from "./ui";

let root: Root;
let container: HTMLDivElement;
const onCancel = vi.fn();

const running: Job = { id: "job-1", state: "running", completed: 2, total: 5, message: "", worksheetId: "w", kind: "generate", missed: [] };

function button(text: string): HTMLButtonElement {
  const found = [...container.querySelectorAll("button")].find((item) => item.textContent?.trim() === text);
  if (!found) throw new Error(`Missing button: ${text}`);
  return found;
}
async function render(job: Job, props: { onCancel?: () => void } = { onCancel }) {
  await act(async () => root.render(createElement(JobProgress, { job, connected: true, onReopen: vi.fn(), ...props })));
}

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  onCancel.mockReset();
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

describe("JobProgress cancel", () => {
  it("offers 작업 중단 on the running card and says the drafts made so far are kept", async () => {
    await render(running);
    expect(container.textContent).toContain("중단해도 지금까지 만든 해설은 그대로 남아요.");
    await act(async () => button("작업 중단").click());
    expect(onCancel).toHaveBeenCalledTimes(1);
    // One request is enough: the button waits for the job's end instead of asking again.
    expect(button("중단하는 중…").disabled).toBe(true);
  });

  it("names what a stopped reading keeps, and shows no button once the job is done", async () => {
    await render({ ...running, kind: "transcribe" });
    expect(container.textContent).toContain("지금까지 읽은 문항은 그대로 남아요.");
    await render({ ...running, state: "failed", message: "작업을 중단했어요. 지금까지 만든 해설은 그대로 남아요." });
    expect(container.querySelector(".job-card-foot")).toBeNull();
    expect(container.textContent).toContain("작업을 중단했어요.");
    expect(container.textContent).toContain("2문항 해설을 만들었어요");
  });

  it("says on the running card that the job is trying problems once more", async () => {
    await render({ ...running, completed: 4, message: "1문항을 한 번 더 시도하고 있어요." });
    expect(container.querySelector(".job-count")?.textContent).toBe("4 / 5문항");
    expect([...container.querySelectorAll(".job-message")].map((item) => item.textContent)).toEqual(["1문항을 한 번 더 시도하고 있어요."]);
    expect(button("작업 중단").disabled).toBe(false);
  });

  it("shows no stop button when the workspace gives none", async () => {
    await render(running, {});
    expect(container.querySelector(".job-card-foot")).toBeNull();
  });
});
