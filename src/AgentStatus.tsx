import { createContext, useContext, useEffect, useId, useRef, useState } from "react";
import type { FocusEvent, KeyboardEvent, ReactNode } from "react";
import { Plug, Unplug } from "lucide-react";
import type { AgentStatus } from "./harness-contracts";
import { agentMissing } from "./useAgentStatus";
import { restoreFocus } from "./focus";
import "./styles/agent.css";

/* Who does the model work on this computer (ADR-015): the teacher's own agent, connected through `./ft up` or a
   skill. The workspace reads the connection once (useAgentStatus) and every screen below reads it from here: the
   top bar's state, the note beside an action that needs an agent, and the job card that waits for one. Without a
   provider (a test, a page outside the workspace) nothing about agents is shown. */
export const AgentStatusContext = createContext<AgentStatus | null>(null);
export const useAgent = () => useContext(AgentStatusContext);

const BACKEND_NAMES: Readonly<Record<string, string>> = { claude: "Claude", codex: "Codex" };

/** What the top bar says while something is connected: every kind of worker by name, and how many answer when
 * there is more than one ("Claude 2개 연결됨" for one worker running two at once). A skill-driven agent (or one
 * this screen does not know) is just "에이전트". */
export function connectedLabel(status: AgentStatus): string {
  const names = [...new Set(status.workers.map((worker) => BACKEND_NAMES[worker.backend] ?? "에이전트"))];
  const who = names.length ? names.join("·") : "에이전트";
  return status.workers.length > 1 ? `${who} ${status.workers.length}개 연결됨` : `${who} 연결됨`;
}

const COPIED_MS = 2000;

/** One terminal command in copyable code. The text can also be selected whole, for a browser that refuses the
 * clipboard. */
function Command({ text }: { readonly text: string }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), COPIED_MS);
    return () => window.clearTimeout(timer);
  }, [copied]);
  const copy = () => {
    void navigator.clipboard?.writeText(text).then(() => setCopied(true)).catch(() => undefined);
  };
  return <span className="agent-command">
    <code translate="no">{text}</code>
    <button type="button" className="button quiet" aria-label={`${text} 복사`} onClick={copy}>{copied ? "복사됨" : "복사"}</button>
    <span className="sr-only" role="status">{copied ? "명령을 복사했어요." : ""}</span>
  </span>;
}

/** A button that opens the help on connecting an agent, anchored to itself: the same help from the top bar, beside
 * an action and on a waiting job card. It follows the menu's rules (controls.tsx Menu): Escape closes it and
 * gives the keyboard back to the button, a press outside or Tab out of it closes it. */
export function AgentHelp({ className = "button quiet", align = "start", children }: {
  readonly className?: string;
  readonly align?: "start" | "end";
  readonly children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const wrapper = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const openNow = useRef(false);
  openNow.current = open;
  useEffect(() => {
    if (!open) return;
    const node = panel.current;
    if (node) {
      // The panel is anchored to its button, which can sit anywhere in a row: it is pushed back inside the window
      // when it would hang over either side (a phone's top bar, a note at the end of a line).
      node.style.translate = "";
      const box = node.getBoundingClientRect();
      const edge = 8;
      const shift = box.left < edge ? edge - box.left : Math.min(0, window.innerWidth - edge - box.right);
      if (shift) node.style.translate = `${shift}px 0`;
      node.scrollIntoView?.({ block: "nearest" });  // jsdom has no scrollIntoView
      node.focus({ preventScroll: true });
    }
    const outside = (event: PointerEvent) => { if (!wrapper.current?.contains(event.target as Node)) setOpen(false); };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);
  // An agent that connects while the help is open takes the button (and the help) off the screen: the keyboard
  // goes on to the page instead of dropping to its top.
  useEffect(() => () => {
    if (openNow.current) restoreFocus(null, () => document.getElementById("workspace-content"));
  }, []);
  const close = () => { setOpen(false); button.current?.focus(); };
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    // Stopped here so the surface behind (the phone's menu drawer) does not close with it.
    if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); }
  };
  // Tab walks out of the help, so it closes behind the keyboard. Back onto its own button it stays: the button's
  // press is what closes it then.
  const onBlur = (event: FocusEvent<HTMLDivElement>) => {
    const next = event.relatedTarget as Node | null;
    if (next !== button.current && !event.currentTarget.contains(next)) setOpen(false);
  };
  return <div ref={wrapper} className={`agent-anchor ${align}`}>
    <button ref={button} type="button" className={className} aria-haspopup="dialog" aria-expanded={open}
      aria-controls={open ? id : undefined} onClick={() => setOpen((value) => !value)}
      onKeyDown={(event) => { if (open && event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); } }}>{children}</button>
    {open ? <div ref={panel} id={id} className="agent-help" role="dialog" aria-label="AI 에이전트 연결 방법" tabIndex={-1} onKeyDown={onKeyDown} onBlur={onBlur}>
      <strong className="agent-help-title">AI 에이전트를 연결해 주세요</strong>
      <p>해설 만들기와 쪽 읽기는 선생님 컴퓨터의 AI 에이전트가 맡아요. 둘 중 편한 방법으로 연결하면 돼요.</p>
      <ol className="agent-ways">
        <li><span className="agent-way">ForTeachers 폴더의 터미널에서 실행하기</span>
          <Command text="./ft up" />
          <span className="agent-way-hint">서버가 이미 켜져 있으면 대신 이 명령을 실행해요.</span>
          <Command text="./ft worker" /></li>
        <li><span className="agent-way">쓰는 에이전트에서 이 폴더를 열고 ‘해설 만들어 줘’라고 말하기</span>
          <span className="agent-way-hint">Claude Code, Codex, Antigravity에서 할 수 있어요.</span></li>
      </ol>
      <p className="agent-help-foot">연결되면 기다리던 작업을 바로 시작해요.</p>
      <button type="button" className="button secondary agent-help-close" onClick={close}>닫기</button>
    </div> : null}
  </div>;
}

/** The top bar's connection state. Connected: a quiet line naming what answers (`missingOnly` leaves that to the
 * status bar). Not connected: a button that opens the help. On an API key, or before the first answer, nothing. */
export function AgentIndicator({ missingOnly = false }: { readonly missingOnly?: boolean }) {
  const status = useAgent();
  if (status?.provider !== "agent") return null;
  if (status.connected) {
    if (missingOnly) return null;
    return <span className="agent-state" role="status"><Plug size={20} strokeWidth={1.75} aria-hidden />
      <span className="agent-label">{connectedLabel(status)}</span></span>;
  }
  return <AgentHelp className="button quiet agent-missing" align="end">
    <Unplug size={20} strokeWidth={1.75} aria-hidden /><span className="agent-label">에이전트 연결 안 됨</span>
  </AgentHelp>;
}

/** One line beside an action that needs an agent, while none is connected. The action stays usable: its request
 * waits for an agent. */
export function AgentNote() {
  const status = useAgent();
  if (!agentMissing(status)) return null;
  return <div className="agent-note"><span>AI 에이전트가 연결되지 않았어요. 연결하면 바로 시작해요.</span>
    <AgentHelp>연결 방법 보기</AgentHelp></div>;
}

/** Whether requests of a running job are waiting with no agent to take them. */
export function useAgentWait(): boolean {
  const status = useAgent();
  return agentMissing(status) && (status?.waiting ?? 0) > 0;
}
