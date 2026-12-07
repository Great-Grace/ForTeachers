import { useEffect, useRef, useState } from "react";
import type { ButtonHTMLAttributes, KeyboardEvent, ReactNode, RefObject } from "react";
import { Archive, Check, CircleCheck, CircleDot, CircleX, Ellipsis, Info, LoaderCircle, Menu, Pencil, Plus, SlidersHorizontal, Trash2, TriangleAlert, X } from "lucide-react";
import type { Job, WorksheetSummary } from "./client";
import { ThemeToggle } from "./ThemeToggle";
import { Menu as MenuButton, MenuAction, MissedBadge } from "./controls";
import { timeLabel } from "./time";
import { nextFocusable, restoreFocus } from "./focus";
import { AgentHelp, AgentIndicator, useAgentWait } from "./AgentStatus";

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  readonly variant?: "primary" | "secondary" | "quiet" | "danger";
};
export function Button({ variant = "secondary", className = "", children, ...props }: ButtonProps) {
  return <button type="button" className={`button ${variant} ${className}`} {...props}>{children}</button>;
}
export function IconButton({ label, className = "", children, ...props }: ButtonHTMLAttributes<HTMLButtonElement> & {
  readonly label: string;
}) {
  return <button type="button" className={`icon-button ${className}`} aria-label={label} title={label} {...props}>{children}</button>;
}
const icon = { size: 20, strokeWidth: 1.75, "aria-hidden": true } as const;
const noticeIcons = { review: TriangleAlert, error: CircleX, success: CircleCheck, info: Info } as const;
export function Notice({ kind = "review", title, tabIndex, children }: {
  readonly kind?: "error" | "review" | "success" | "info";
  readonly title?: string;
  /** -1 lets the caller move the keyboard to the notice when it answers a click made somewhere else. */
  readonly tabIndex?: -1;
  readonly children: ReactNode;
}) {
  const Icon = noticeIcons[kind];
  return <div className={`notice ${kind}`} role={kind === "error" ? "alert" : "status"} tabIndex={tabIndex}>
    <Icon className="notice-icon" {...icon} /><div className="notice-content">
      {title ? <div className="notice-text"><strong>{title}</strong>{children}</div> : children}
    </div></div>;
}
export function Brand() {
  return <div className="brand" translate="no"><span className="brand-mark" aria-hidden="true">f.</span><span>ForTeachers</span></div>;
}
export function WorkspaceNavigation({ worksheetId, worksheets, locked, open, panelRef, onClose, onStart, onOpen, onAccount, accountActive, onStyle, styleActive = false, worksheetActions }: {
  readonly accountActive: boolean;
  readonly onStyle?: () => void;
  readonly styleActive?: boolean;
  readonly worksheetActions?: ReactNode;
  readonly open: boolean;
  readonly panelRef: RefObject<HTMLElement>;
  readonly onClose: () => void;
  readonly worksheetId: string | null;
  readonly worksheets: readonly WorksheetSummary[];
  readonly locked: boolean;
  readonly onStart: () => void;
  readonly onOpen: (id: string) => void;
  readonly onAccount: () => void;
}) {
  return <aside ref={panelRef} className={`workspace-nav ${open ? "open" : ""}`} aria-label="작업공간 메뉴">
    <div className="nav-head"><Brand /><IconButton className="nav-close" label="메뉴 닫기" onClick={onClose}><X {...icon} /></IconButton></div>
    <Button className="nav-new" variant="secondary" disabled={locked} onClick={onStart}><Plus {...icon} />새 해설지 만들기</Button>
    <nav className="saved-work" aria-label="내 해설지"><h2>내 해설지</h2>
      {worksheets.length ? worksheets.map((item) => <button type="button" key={item.id} className={`saved-item ${worksheetId === item.id ? "selected" : ""}`}
        disabled={locked} aria-current={worksheetId === item.id ? "page" : undefined} title={item.title} onClick={() => onOpen(item.id)}>
        <strong>{item.title}</strong><span className="saved-item-meta"><span>{item.problemCount}문항</span><span>{timeLabel(item.updatedAt)}</span></span></button>) : <p className="muted">첫 해설지를 만들어 보세요.</p>}
    </nav>
    {worksheetActions ? <section className="nav-worksheet" aria-label="이 해설지">{worksheetActions}</section> : null}
    <footer className="nav-footer"><ThemeToggle />
      {onStyle ? <Button variant="quiet" onClick={onStyle} aria-current={styleActive ? "page" : undefined}><SlidersHorizontal {...icon} />내 해설 스타일</Button> : null}
      <Button variant="quiet" onClick={onAccount} aria-current={accountActive ? "page" : undefined}><Archive {...icon} />내 데이터</Button></footer>
  </aside>;
}
/** The worksheet title as a heading that turns into a field: Enter or leaving the field commits, Escape restores. */
function TitleEditor({ title, disabled, onRename }: {
  readonly title: string;
  readonly disabled: boolean;
  readonly onRename: (title: string) => void;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const editing = useRef(false);
  const returnFocus = useRef(false);
  const button = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const isEditing = draft !== null;
  useEffect(() => {
    if (isEditing) { input.current?.focus(); input.current?.select(); }
    else if (returnFocus.current) { returnFocus.current = false; button.current?.focus(); }
  }, [isEditing]);
  const finish = (commit: boolean, refocus: boolean) => {
    if (!editing.current || draft === null) return;
    editing.current = false; returnFocus.current = refocus;
    const next = draft.trim();
    setDraft(null);
    if (commit && next && next !== title) onRename(next);
  };
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter" && !event.nativeEvent.isComposing) { event.preventDefault(); finish(true, true); }
    if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); finish(false, true); }
  };
  // The field stays inside the h1: an edit that dropped the heading would leave the page (a phone's title edit is the
  // same page) without its one visible heading, which screen readers and the structure check both read as a defect.
  if (draft !== null) return <h1><input className="title-input" aria-label="해설지 제목" value={draft} maxLength={120} autoComplete="off"
    ref={input} onChange={(event) => setDraft(event.target.value)} onKeyDown={onKeyDown} onBlur={() => finish(true, false)} /></h1>;
  // aria-disabled rather than disabled: the save that follows a commit locks the header, and a disabled button
  // would drop the focus this component hands back.
  return <h1><button ref={button} type="button" className="title-button" aria-disabled={disabled || undefined} title="제목 고치기"
    onClick={() => { if (disabled) return; editing.current = true; setDraft(title); }}><span>{title}</span><Pencil className="title-pencil" size={16} strokeWidth={1.75} aria-hidden /></button></h1>;
}
type HeaderBase = {
  readonly title: string;
  readonly menuOpen: boolean;
  readonly onMenu: () => void;
  readonly children?: ReactNode;
};
/** A worksheet header carries save, rename and delete; a plain page (내 데이터) only names itself. */
type HeaderProps = HeaderBase & (
  | {
    readonly worksheetOpen: true;
    readonly busy: string | null;
    readonly dirty: boolean;
    readonly locked: boolean;
    readonly deleteDisabled: boolean;
    readonly onRename: (title: string) => void;
    readonly onDelete: () => void;
    readonly onSave: () => void;
  }
  | { readonly worksheetOpen?: false }
);
/** Where the open worksheet's save stands: a request under way, unsaved edits, or saved. */
function SaveState({ busy, dirty }: { readonly busy: string | null; readonly dirty: boolean }) {
  const SaveIcon = busy ? LoaderCircle : dirty ? CircleDot : Check;
  return <span className="save-state" role="status"><SaveIcon {...icon} /><span className="save-state-label">{busy ? `${busy}…` : dirty ? "저장하지 않은 변경" : "저장됨"}</span></span>;
}
export function WorkspaceHeader(props: HeaderProps) {
  const worksheet = props.worksheetOpen === true ? props : null;
  return <header className="workspace-topbar"><div className="topbar-row">
    <IconButton className="nav-toggle" label="메뉴 열기" aria-expanded={props.menuOpen} onClick={props.onMenu}><Menu {...icon} /></IconButton>
    <div className="workspace-header">{worksheet ? <TitleEditor title={worksheet.title} disabled={worksheet.locked} onRename={worksheet.onRename} /> : <h1 title={props.title}>{props.title}</h1>}
      <div className="cluster"><AgentIndicator />{worksheet ? <>
        <SaveState busy={worksheet.busy} dirty={worksheet.dirty} />
        {/* aria-disabled, not disabled: the save itself makes the button unavailable, and a disabled element
            would drop the keyboard user who just pressed it onto the page body. */}
        <Button className="header-save" aria-disabled={worksheet.locked || !worksheet.dirty || undefined}
          onClick={() => { if (!worksheet.locked && worksheet.dirty) worksheet.onSave(); }}>저장</Button>
        <MenuButton label="해설지 메뉴" trigger={null} iconOnly icon={<Ellipsis {...icon} />}>{(close) =>
          <MenuAction danger disabled={worksheet.deleteDisabled} onSelect={() => { close(); worksheet.onDelete(); }}>
            <Trash2 {...icon} />이 해설지 삭제</MenuAction>}</MenuButton>
      </> : null}</div></div></div>
    {props.children}</header>;
}
/** What a stopped job leaves behind, by kind: the running card says it next to 작업 중단. */
const CANCEL_HINTS = {
  generate: "중단해도 지금까지 만든 해설은 그대로 남아요.",
  transcribe: "중단해도 지금까지 읽은 문항은 그대로 남아요.",
  figures: "중단하면 그림을 붙이지 않아요.",
} as const;
const WAITING_TITLE = "AI 에이전트 연결을 기다리고 있어요…";
export function JobProgress({ job, connected, reconnecting = false, onReopen, onCancel, labelOf, onShowMissed }: {
  readonly job: Job | null;
  readonly connected: boolean;
  /** The progress stream is being reopened; the work itself goes on, so this is a status, not a warning. */
  readonly reconnecting?: boolean;
  readonly onReopen: () => void;
  /** Asks the server to stop the job; the button then waits for the job's end instead of asking twice. */
  readonly onCancel?: () => void;
  /** How the worksheet names a job's problem ("미적분 24번"), so a failed draft is named, not printed as an id. */
  readonly labelOf?: (problemId: string) => string | undefined;
  readonly onShowMissed?: (problemId: string) => void;
}) {
  const [dismissed, setDismissed] = useState<string | null>(null);
  const [missedOpen, setMissedOpen] = useState(false);
  const [stopping, setStopping] = useState<string | null>(null);
  // Requests no agent has picked up: the card says what it is waiting for instead of standing still.
  const waitingForAgent = useAgentWait();
  if (!job || dismissed === job.id) return null;
  const running = job.state === "queued" || job.state === "running";
  const unit = job.kind === "generate" ? "문항" : "쪽";
  const runningTitle = { transcribe: "문제지 쪽을 읽고 있어요…", figures: "문제지에서 그림을 찾고 있어요…", generate: "해설을 만들고 있어요…" }[job.kind];
  const share = job.total > 0 ? Math.min(100, Math.round((job.completed / job.total) * 100)) : 0;
  if (running) {
    return <section className="job-card" aria-live="polite">
      <div className="job-card-head"><strong>{waitingForAgent ? WAITING_TITLE : runningTitle}</strong><span className="job-count">{job.completed} / {job.total}{unit}</span></div>
      <div className="progress-track" role="progressbar" aria-label={runningTitle} aria-valuemin={0} aria-valuemax={Math.max(1, job.total)} aria-valuenow={job.completed}>
        <span style={{ inlineSize: `${share}%` }} />
      </div>
      {waitingForAgent ? <div className="agent-note" role="status"><span>연결하면 바로 이어서 해요.</span>
        <AgentHelp>연결 방법 보기</AgentHelp></div> : null}
      {job.message ? <p className="job-message">{job.message}</p> : null}
      {/* Each failure is on the job as it happens; its badge and reason are on the problem already. */}
      {job.missed.length ? <p className="job-message">{job.missed.length}문항은 만들지 못했어요. 문항을 열면 사유가 보여요.</p> : null}
      {reconnecting ? <p className="job-message job-reconnecting" role="status">진행 상태를 다시 연결하고 있어요. 서버의 작업은 계속돼요.</p> : null}
      {!connected ? <Button onClick={onReopen}>작업 다시 열기</Button> : null}
      {onCancel ? <div className="job-card-foot">
        <span className="job-hint">{CANCEL_HINTS[job.kind]}</span>
        <Button variant="quiet" disabled={stopping === job.id} onClick={() => { setStopping(job.id); onCancel(); }}>
          {stopping === job.id ? "중단하는 중…" : "작업 중단"}</Button>
      </div> : null}
    </section>;
  }
  // A generation that made some drafts and missed others is a partial success, not a failed job: the card says how
  // many were made, and the missed ones are listed with their reasons instead of repeating the server sentence.
  const missed = job.missed;
  const failed = job.state === "failed";
  const made = job.kind === "generate" ? Math.max(0, job.completed - missed.length) : job.completed;
  const partial = failed && made > 0;
  const title = job.kind === "generate"
    ? made > 0 ? `${made}문항 해설을 만들었어요` : "해설을 만들지 못했어요"
    : job.kind === "transcribe"
      ? made > 0 ? `문제지 ${made}쪽을 읽었어요` : "문제지 쪽을 읽지 못했어요"
      : failed ? "그림을 찾지 못했어요" : "문제지에서 그림을 찾아봤어요";
  const Icon = !failed ? CircleCheck : partial ? TriangleAlert : CircleX;
  return <section className={`job-card done${partial ? " partial" : failed ? " failed" : ""}`} aria-live="polite">
    <div className="job-card-head">
      <Icon size={20} strokeWidth={1.75} aria-hidden />
      <strong>{title}</strong>
      <div className="job-card-actions">
        {missed.length && onShowMissed ? <Button variant="quiet" aria-expanded={missedOpen} onClick={() => setMissedOpen((value) => !value)}>
          {missedOpen ? "만들지 못한 문항 접기" : "만들지 못한 문항 보기"}</Button> : null}
        {/* The card leaves with the button; the keyboard goes on to the next control instead of the page top (UC-E08). */}
        <IconButton label="작업 알림 닫기" onClick={(event) => {
          const next = nextFocusable(event.currentTarget.closest(".job-card") ?? event.currentTarget);
          setDismissed(job.id);
          restoreFocus(null, () => next);
        }}><X {...icon} /></IconButton>
      </div>
    </div>
    {/* The detail is its own sentence under the title; a run-on line read as one long result. For missed problems it
        is the server's summary by kind, the same reasons the problems show. */}
    {job.message ? <p className="job-message">{job.message}</p>
      : missed.length ? <p className="job-message">{missed.length}문항은 만들지 못했어요.</p> : null}
    {missedOpen && missed.length ? <ul className="job-missed">{missed.map((item) => <li key={item.problemId}>
      <span>{labelOf?.(item.problemId) ?? "?"}</span>
      <MissedBadge cause={item.cause} />
      {onShowMissed ? <Button variant="quiet" onClick={() => onShowMissed(item.problemId)}>열기</Button> : null}
    </li>)}</ul> : null}
  </section>;
}

export function Showcase() {
  return <main className="showcase"><Brand /><h1>컴포넌트 상태</h1>
    <section className="cluster"><Button variant="primary">해설 제작</Button><Button>저장</Button>
      <Button variant="quiet">다시 열기</Button><Button variant="danger">삭제</Button><Button disabled>저장 중</Button></section>
    <label className="field">문항 메모<textarea defaultValue="인수분해하는 이유를 설명해 주세요." /></label>
    <Notice>원문 조건을 확인해 주세요.</Notice><Notice kind="error">저장하지 못했습니다. 수정 내용은 유지됩니다.</Notice>
    <Notice kind="success">원문 확인 완료</Notice>
    <button type="button" className="problem-item selected" aria-current="true"><span>01</span><strong>문항 확인 완료</strong></button>
    <button type="button" className="problem-item"><span>02</span><strong>확인 필요</strong></button>
  </main>;
}
