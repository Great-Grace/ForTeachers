import { act, createElement } from "react";
import type { ReactElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AgentIndicator, AgentNote, AgentStatusContext } from "./AgentStatus";
import { agentStatusSchema, newProblem } from "./client";
import type { AgentStatus, Job, Worksheet } from "./client";
import { FrameView } from "./FrameStage";
import { TranscribeAction } from "./TranscribeAction";
import { JobProgress } from "./ui";
import { AGENT_POLL_MS, useAgentStatus } from "./useAgentStatus";

const api = vi.hoisted(() => ({ getAgentStatus: vi.fn() }));
vi.mock("./client", async (importOriginal) => ({ ...await importOriginal<typeof import("./client")>(), ...api }));

let root: Root;
let container: HTMLDivElement;

const worker = (backend: string, name = backend) => ({ name, backend, busy: false });
const agent = (patch: Partial<AgentStatus> = {}): AgentStatus =>
  ({ provider: "agent", connected: false, workers: [], waiting: 0, answering: 0, ...patch });
const connected = (...backends: string[]) => agent({ connected: true, workers: backends.map((backend, index) => worker(backend, `w${index}`)) });

async function render(status: AgentStatus | null, child: ReactElement) {
  await act(async () => root.render(createElement(AgentStatusContext.Provider, { value: status }, child)));
}
function button(text: string): HTMLButtonElement {
  const found = [...container.querySelectorAll("button")].find((item) => item.textContent?.trim() === text);
  if (!found) throw new Error(`Missing button: ${text}`);
  return found;
}
const help = () => container.querySelector<HTMLElement>(".agent-help");
const key = (target: Element, name: string) => act(async () => {
  target.dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true, cancelable: true }));
});

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  api.getAgentStatus.mockReset();
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("agent status contract", () => {
  it("reads the server's answer, and one without the counts", () => {
    const full = { provider: "agent", connected: true, workers: [{ name: "w1", backend: "claude", busy: true }], waiting: 2, answering: 1 };
    expect(agentStatusSchema.parse(full)).toEqual(full);
    expect(agentStatusSchema.parse({ provider: "anthropic", connected: false })).toEqual(
      { provider: "anthropic", connected: false, workers: [], waiting: 0, answering: 0 });
    expect(agentStatusSchema.safeParse({ provider: "agent" }).success).toBe(false);
  });
});

/** Every status the hook returned, in render order; reset before each test. */
let seen: (AgentStatus | null)[] = [];
function Probe({ working }: { readonly working: boolean }) {
  seen.push(useAgentStatus(working));
  return null;
}

describe("useAgentStatus", () => {
  const mount = (working = false) => act(async () => root.render(createElement(Probe, { working })));
  const pass = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
  const calls = () => api.getAgentStatus.mock.calls.length;
  const hide = (hidden: boolean) => {
    Object.defineProperty(document, "hidden", { configurable: true, get: () => hidden });
    document.dispatchEvent(new Event("visibilitychange"));
  };

  beforeEach(() => { seen = []; vi.useFakeTimers(); });
  afterEach(() => { Reflect.deleteProperty(document, "hidden"); });

  it("asks at once and then every 20 seconds while an agent is connected and nothing runs", async () => {
    api.getAgentStatus.mockResolvedValue(connected("claude"));
    await mount();
    expect(calls()).toBe(1);
    expect(seen.at(-1)).toEqual(connected("claude"));
    await pass(AGENT_POLL_MS.watching * 3);
    expect(calls()).toBe(1);
    await pass(AGENT_POLL_MS.resting - AGENT_POLL_MS.watching * 3);
    expect(calls()).toBe(2);
  });

  it("asks every 5 seconds while no agent is connected", async () => {
    api.getAgentStatus.mockResolvedValue(agent());
    await mount();
    await pass(AGENT_POLL_MS.watching * 3);
    expect(calls()).toBe(4);
  });

  it("asks at once when a job starts, and every 5 seconds while it runs", async () => {
    api.getAgentStatus.mockResolvedValue(connected("codex"));
    await mount();
    await mount(true);
    expect(calls()).toBe(2);
    await pass(AGENT_POLL_MS.watching * 2);
    expect(calls()).toBe(4);
  });

  it("asks nothing while the tab is hidden and asks at once when it is shown again", async () => {
    api.getAgentStatus.mockResolvedValue(agent());
    await mount();
    await act(async () => hide(true));
    await pass(AGENT_POLL_MS.watching * 4);
    expect(calls()).toBe(1);
    await act(async () => hide(false));
    expect(calls()).toBe(2);
  });

  it("keeps the last answer when a request fails, and goes on asking", async () => {
    api.getAgentStatus.mockResolvedValueOnce(agent({ waiting: 1 })).mockRejectedValue(new Error("offline"));
    await mount();
    await pass(AGENT_POLL_MS.watching * 2);
    expect(calls()).toBe(3);
    expect(seen.at(-1)).toEqual(agent({ waiting: 1 }));
  });

  it("asks an install on an API key once", async () => {
    api.getAgentStatus.mockResolvedValue(agent({ provider: "anthropic" }));
    await mount();
    await mount(true);
    await pass(AGENT_POLL_MS.resting * 3);
    expect(calls()).toBe(1);
  });
});

describe("AgentIndicator", () => {
  const show = (status: AgentStatus | null) => render(status, createElement(AgentIndicator));

  it("names what answers while it is connected", async () => {
    await show(connected("claude"));
    expect(container.querySelector(".agent-state")?.textContent).toBe("Claude 연결됨");
    expect(container.querySelector("button")).toBeNull();
    await show(connected("codex"));
    expect(container.textContent).toBe("Codex 연결됨");
    await show(connected("skill"));
    expect(container.textContent).toBe("에이전트 연결됨");
    await show(connected("replay"));
    expect(container.textContent).toBe("에이전트 연결됨");
    // Connected through a request still being answered by a worker the list no longer names.
    await show(agent({ connected: true }));
    expect(container.textContent).toBe("에이전트 연결됨");
  });

  it("names every kind of worker once and counts them", async () => {
    await show(connected("codex", "claude", "skill"));
    expect(container.textContent).toBe("Codex·Claude·에이전트 3개 연결됨");
    await show(connected("claude", "claude"));
    expect(container.textContent).toBe("Claude 2개 연결됨");
    await show(connected("replay", "skill"));
    expect(container.textContent).toBe("에이전트 2개 연결됨");
  });

  it("offers the help while nothing is connected", async () => {
    await show(agent());
    const trigger = button("에이전트 연결 안 됨");
    expect(trigger.getAttribute("aria-expanded")).toBe("false");
    expect(help()).toBeNull();
  });

  it("shows nothing on an API key or before the first answer", async () => {
    await show(agent({ provider: "anthropic" }));
    expect(container.innerHTML).toBe("");
    await show(agent({ provider: "openai", connected: true, workers: [worker("claude")] }));
    expect(container.innerHTML).toBe("");
    await show(null);
    expect(container.innerHTML).toBe("");
  });
});

describe("agent help", () => {
  const open = async () => {
    await render(agent(), createElement(AgentIndicator));
    const trigger = button("에이전트 연결 안 됨");
    trigger.focus();
    await act(async () => trigger.click());
    return trigger;
  };

  it("opens under its button with both ways to connect and takes the keyboard", async () => {
    const trigger = await open();
    const panel = help();
    expect(trigger.getAttribute("aria-expanded")).toBe("true");
    expect(trigger.getAttribute("aria-controls")).toBe(panel?.id);
    expect(panel?.getAttribute("role")).toBe("dialog");
    expect(panel?.getAttribute("aria-label")).toBe("AI 에이전트 연결 방법");
    expect([...panel?.querySelectorAll("code") ?? []].map((code) => code.textContent)).toEqual(["./ft up", "./ft worker"]);
    expect(panel?.textContent).toContain("쓰는 에이전트에서 이 폴더를 열고 ‘해설 만들어 줘’라고 말하기");
    expect(document.activeElement).toBe(panel);
  });

  it("closes on Escape and gives the keyboard back to its button", async () => {
    const trigger = await open();
    const outer = vi.fn();
    document.addEventListener("keydown", outer);
    await key(help() as HTMLElement, "Escape");
    document.removeEventListener("keydown", outer);
    expect(help()).toBeNull();
    expect(trigger.getAttribute("aria-expanded")).toBe("false");
    expect(document.activeElement).toBe(trigger);
    // The drawer behind listens for Escape on the document; this one was the help's.
    expect(outer).not.toHaveBeenCalled();
  });

  it("closes on 닫기, on a second press of its button and on a press outside", async () => {
    const trigger = await open();
    await act(async () => button("닫기").click());
    expect(help()).toBeNull();
    expect(document.activeElement).toBe(trigger);
    await act(async () => trigger.click());
    expect(help()).not.toBeNull();
    await act(async () => trigger.click());
    expect(help()).toBeNull();
    await act(async () => trigger.click());
    // jsdom has no PointerEvent constructor everywhere; the listener only reads the target.
    await act(async () => { document.body.dispatchEvent(new Event("pointerdown", { bubbles: true })); });
    expect(help()).toBeNull();
  });

  it("closes when Tab leaves it, and stays for its own button", async () => {
    const trigger = await open();
    const elsewhere = document.createElement("button");
    document.body.appendChild(elsewhere);
    await act(async () => trigger.focus());
    expect(help()).not.toBeNull();
    await act(async () => help()?.focus());
    await act(async () => elsewhere.focus());
    expect(help()).toBeNull();
    elsewhere.remove();
  });

  it("copies a command and says so", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
    await open();
    const copy = container.querySelector<HTMLButtonElement>('button[aria-label="./ft up 복사"]');
    await act(async () => copy?.click());
    expect(writeText).toHaveBeenCalledWith("./ft up");
    expect(copy?.textContent).toBe("복사됨");
    expect(help()?.querySelector("[role=status]")?.textContent).toBe("명령을 복사했어요.");
  });
});

describe("where the model work starts", () => {
  const worksheet: Worksheet = {
    id: "w", title: "T", revision: 1, frame: "standard", audience: "m1", source: null, updatedAt: "2026-12-01T00:00:00Z", jobId: null,
    problems: [{ ...newProblem(0, 1), id: "p1", number: "1", text: "1번", confirmed: true }],
  };
  const NOTE = "AI 에이전트가 연결되지 않았어요. 연결하면 바로 시작해요.";
  const frame = createElement(FrameView, {
    worksheet, locked: false, capabilities: { generation: true, extraction: true, reason: null },
    onChange: vi.fn(), onGenerate: vi.fn(), onStage: vi.fn(), onSelect: vi.fn(),
  });
  const reading = createElement(TranscribeAction, { worksheet, unread: [1], locked: false, onTranscribe: vi.fn() });

  it("says beside 해설 만들기 that no agent is connected, and leaves the button usable", async () => {
    await render(agent(), frame);
    expect(container.querySelector(".agent-note")?.textContent).toContain(NOTE);
    expect(button("해설 만들기").disabled).toBe(false);
    await act(async () => button("연결 방법 보기").click());
    expect(help()?.textContent).toContain("./ft up");
  });

  it("says the same beside the reading action", async () => {
    await render(agent(), reading);
    expect(container.querySelector(".transcribe-action .agent-note")?.textContent).toContain(NOTE);
    expect(button("스캔한 쪽 읽기").disabled).toBe(false);
  });

  it("says nothing with an agent connected, on an API key or outside the workspace", async () => {
    for (const status of [connected("claude"), agent({ provider: "anthropic" }), null]) {
      await render(status, frame);
      expect(container.querySelector(".agent-note")).toBeNull();
      await render(status, reading);
      expect(container.querySelector(".agent-note")).toBeNull();
    }
  });

  it("is one sentence and one button", async () => {
    await render(agent(), createElement(AgentNote));
    expect(container.querySelector(".agent-note")?.textContent).toBe(`${NOTE}연결 방법 보기`);
  });
});

describe("a job that waits for an agent", () => {
  const running: Job = { id: "job-1", state: "running", completed: 0, total: 3, message: "", worksheetId: "w", kind: "generate", missed: [] };
  const card = (job: Job) => createElement(JobProgress, { job, connected: true, onReopen: vi.fn(), onCancel: vi.fn() });

  it("says it is waiting for an agent while requests wait and none is connected", async () => {
    await render(agent({ waiting: 2 }), card(running));
    expect(container.querySelector(".job-card-head strong")?.textContent).toBe("AI 에이전트 연결을 기다리고 있어요…");
    expect(container.querySelector(".job-card .agent-note")?.textContent).toContain("연결하면 바로 이어서 해요.");
    expect(button("작업 중단").disabled).toBe(false);
    await act(async () => button("연결 방법 보기").click());
    expect(help()).not.toBeNull();
  });

  it("keeps its usual words otherwise", async () => {
    for (const status of [agent(), connected("claude"), agent({ connected: true, waiting: 2 }), agent({ provider: "openai", waiting: 2 }), null]) {
      await render(status, card(running));
      expect(container.querySelector(".job-card-head strong")?.textContent).toBe("해설을 만들고 있어요…");
      expect(container.querySelector(".agent-note")).toBeNull();
    }
    await render(agent({ waiting: 2 }), card({ ...running, state: "failed", message: "끝났어요." }));
    expect(container.querySelector(".agent-note")).toBeNull();
  });
});
