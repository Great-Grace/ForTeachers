import { useCallback, useEffect, useId, useRef, useState } from "react";
import type { FocusEvent, KeyboardEvent, ReactNode } from "react";
import {
  BadgeCheck, ChevronDown, CircleCheck, CircleDashed, CircleHelp, CircleX, Clock, FilePen, FileX, GitCompare, GraduationCap,
  Image, LoaderCircle, Lock, PenOff, Ruler, Sigma, SlidersHorizontal, TriangleAlert, X,
} from "lucide-react";
import type { MissedCause } from "./harness-contracts";
import "./styles/components.css";
import { restoreFocus } from "./focus";

/* Shared pieces of DESIGN.md v2 section 5 that more than one workspace screen uses:
   segmented control (5.2), status badge (5.5), alert dialog (5.10), menu (5.1, 5.17) and toast (5.11). */

export type Tone = "neutral" | "info" | "success" | "warning" | "danger" | "accent";

export function Badge({ tone = "neutral", icon, children }: {
  readonly tone?: Tone;
  readonly icon?: ReactNode;
  readonly children: ReactNode;
}) {
  return <span className={`status-badge ${tone}`}>{icon}{children}</span>;
}

/* One map for every status word (5.5). Raw machine values never reach the screen. */
const STATUS = {
  unconfirmed: { word: "확인 필요", tone: "warning", Icon: CircleDashed },
  confirmed: { word: "확인 완료", tone: "success", Icon: CircleCheck },
  figure: { word: "그림 확인 필요", tone: "warning", Icon: Image },
  figureConfirmed: { word: "그림 확인됨", tone: "success", Icon: Image },
  // A figure cut from the page that solving does not need: the tile still says the problem has one.
  figureAttached: { word: "그림 있음", tone: "neutral", Icon: Image },
  // The server's rule checks found something in the reading (two problems in one, a footer, a broken number run).
  readIssue: { word: "읽기 점검", tone: "warning", Icon: TriangleAlert },
  generating: { word: "만드는 중", tone: "info", Icon: LoaderCircle },
  draft: { word: "검토할 초안", tone: "warning", Icon: FilePen },
  approved: { word: "승인됨", tone: "success", Icon: BadgeCheck },
  verified: { word: "검산됨", tone: "success", Icon: Sigma },
  crossChecked: { word: "교차 확인됨", tone: "success", Icon: GitCompare },
  unverified: { word: "미검증", tone: "warning", Icon: CircleHelp },
  failed: { word: "제작 실패", tone: "danger", Icon: CircleX },
  locked: { word: "잠김", tone: "neutral", Icon: Lock },
  // The version row keeps its number and approval count in its name; this word only adds the state (QA I).
  current: { word: "지금 판본", tone: "neutral", Icon: null },
} as const;

export type StatusKey = keyof typeof STATUS;

export function StatusBadge({ status }: { readonly status: StatusKey }) {
  const { word, tone, Icon } = STATUS[status];
  const icon = Icon ? <Icon size={12} strokeWidth={1.75} aria-hidden className={status === "generating" ? "spin" : undefined} /> : null;
  return <Badge tone={tone} icon={icon}>{word}</Badge>;
}

/* Why the last generation left a problem without a draft, by kind (server/reasons.py); one map for the job card,
   rail and editor (5.5). Red only where the explanation itself failed; amber where the teacher has a next step. */
const MISSED = {
  figure: { word: "그림 확인 필요", tone: "warning", Icon: Image },
  changed: { word: "문항 변경됨", tone: "warning", Icon: CircleDashed },
  unverified: { word: "검산 실패", tone: "danger", Icon: CircleX },
  source: { word: "글 확인 필요", tone: "warning", Icon: FileX },
  transient: { word: "응답 지연", tone: "warning", Icon: Clock },
  limit: { word: "길이 초과", tone: "warning", Icon: Ruler },
  audience: { word: "학년 범위 밖", tone: "warning", Icon: GraduationCap },
  narration: { word: "해설 문장 실패", tone: "warning", Icon: PenOff },
  style: { word: "스타일과 맞지 않음", tone: "warning", Icon: SlidersHorizontal },
  unknown: { word: "제작 실패", tone: "danger", Icon: CircleX },
} as const satisfies Record<MissedCause, { word: string; tone: Tone; Icon: unknown }>;
export const MISSED_WORDS = Object.fromEntries(Object.entries(MISSED).map(([cause, { word }]) => [cause, word])) as
  Readonly<Record<MissedCause, string>>;

export function MissedBadge({ cause }: { readonly cause: MissedCause }) {
  const { word, tone, Icon } = MISSED[cause];
  return <Badge tone={tone} icon={<Icon size={12} strokeWidth={1.75} aria-hidden />}>{word}</Badge>;
}

export type SegmentOption<T extends string> = { readonly value: T; readonly label: string; readonly disabled?: boolean };

export function Segmented<T extends string>({ label, value, options, onChange, disabled = false }: {
  readonly label: string;
  readonly value: T;
  readonly options: readonly SegmentOption<T>[];
  readonly onChange: (value: T) => void;
  readonly disabled?: boolean;
}) {
  const name = useId();
  return <fieldset className="segmented" aria-label={label} disabled={disabled}>
    <legend className="sr-only">{label}</legend>
    {options.map((option) => <label className="segment" key={option.value}>
      <input type="radio" name={name} checked={value === option.value} disabled={option.disabled}
        onChange={() => onChange(option.value)} />
      <span>{option.label}</span>
    </label>)}
  </fieldset>;
}

/** Opens a dialog element as a modal and returns what had the focus before it, read before the modal takes it. */
function openModal(node: HTMLDialogElement): HTMLElement | null {
  const active = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  if (typeof node.showModal === "function") node.showModal();
  else node.setAttribute("open", "");  // jsdom has no showModal; tests read the same DOM.
  return active;
}

/** Native `<dialog>` so the browser supplies the focus trap, Escape and an inert background (5.10). The safe button
 * reads 닫기, not 취소: "취소" can read as undoing the work in progress (Toss Apps-in-Toss UX writing guide). */
export function AlertDialog({ open, title, description, confirmLabel, cancelLabel = "닫기", tone = "primary", onConfirm, onCancel }: {
  readonly open: boolean;
  readonly title: string;
  readonly description: string;
  readonly confirmLabel: string;
  readonly cancelLabel?: string;
  readonly tone?: "primary" | "danger";
  readonly onConfirm: () => void;
  readonly onCancel: () => void;
}) {
  const id = useId();
  const opener = useRef<HTMLElement | null>(null);
  const attach = useCallback((node: HTMLDialogElement | null) => {
    if (!node || node.open) return;
    // The trigger is where focus goes back when the dialog closes.
    opener.current = openModal(node);
  }, []);
  // Closing by Esc, 닫기 or a confirmed action removes the dialog; a keyboard user must land back on the trigger.
  // A trigger that cannot take focus any more (inside a drawer that closed, or removed by the action) hands it to
  // the main content instead of the page body (UC-I03).
  useEffect(() => {
    if (open) return;
    const target = opener.current;
    opener.current = null;
    if (target?.isConnected) target.focus();
    // A trigger still busy (disabled while the confirmed action runs) gets the focus back once it is usable.
    if (target && document.activeElement !== target) restoreFocus(target, () => document.getElementById("workspace-content"));
  }, [open]);
  if (!open) return null;
  // Escape is answered on the keydown: that stops the browser's close request before it runs, so a dialog opened
  // without user activation (where the close watcher ignores a cancelled `cancel` and may close the enclosing
  // drawer with it) still closes only itself, and the key never reaches the surface behind. `cancel`/`close` stay
  // as a fallback so a browser-initiated close keeps `open` in step.
  const onKeyDown = (event: KeyboardEvent<HTMLDialogElement>) => {
    if (event.key !== "Escape") return;
    event.preventDefault();
    event.stopPropagation();
    onCancel();
  };
  return <dialog ref={attach} className="alert-dialog" aria-labelledby={id} onKeyDown={onKeyDown}
    onCancel={(event) => { event.preventDefault(); onCancel(); }} onClose={onCancel}>
    <h2 id={id}>{title}</h2>
    <p>{description}</p>
    <div className="dialog-actions">
      {/* The safe choice holds the initial focus and the Enter default; a destructive outcome never does. */}
      <button type="button" className="button secondary" onClick={onCancel}>{cancelLabel}</button>
      <button type="button" className={`button ${tone === "danger" ? "danger-solid" : "primary"}`} onClick={onConfirm}>{confirmLabel}</button>
    </div>
  </dialog>;
}

const menuItems = (menu: HTMLElement | null) => [...menu?.querySelectorAll<HTMLElement>("[role=menuitem]:not(:disabled)") ?? []];
const radioGroup = (menu: HTMLElement | null, radio: HTMLInputElement) =>
  [...menu?.querySelectorAll<HTMLInputElement>("input[type=radio]:not(:disabled)") ?? []].filter((other) => other.name === radio.name);
/** Every control an arrow key can land on: the menu items and, for a segmented control inside the menu, its chosen
 * radio only (a roving radio group, as in the toolbar): the arrows inside the group change the choice. */
const menuStops = (menu: HTMLElement | null) =>
  [...menu?.querySelectorAll<HTMLElement>("[role=menuitem]:not(:disabled), input[type=radio]:not(:disabled)") ?? []]
    .filter((stop) => {
      if (!(stop instanceof HTMLInputElement)) return true;
      const group = radioGroup(menu, stop);
      return stop.checked || (stop === group[0] && !group.some((radio) => radio.checked));
    });

/** A menu button: `ellipsis`-style when iconOnly, otherwise a normal button with a chevron (5.1, 5.17, 5.14). */
export function Menu({ label, trigger, icon, iconOnly = false, variant = "secondary", align = "end", children }: {
  readonly label: string;
  readonly trigger: ReactNode;
  readonly icon?: ReactNode;
  readonly iconOnly?: boolean;
  readonly variant?: "primary" | "secondary" | "quiet";
  readonly align?: "start" | "end";
  readonly children: (close: () => void) => ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const wrapper = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    // With every item disabled (exports locked) the menu itself takes focus, so Escape and Tab still close it.
    // The whole menu comes into view first: on a short window (200% zoom) it would hang below the fold (UC-H01).
    // Where the page cannot scroll that far, the menu scrolls inside itself instead.
    const node = menu.current;
    node?.scrollIntoView?.({ block: "nearest" });  // jsdom has no scrollIntoView
    if (node) {
      // A toast pinned to the bottom (the last export's "내려받았어요") would sit over the lowest items and take their
      // clicks, so the menu ends above it (UC-H03 on zoom200).
      const floor = Math.min(window.innerHeight, ...[...document.querySelectorAll<HTMLElement>(".toast")].map((toast) => toast.getBoundingClientRect().top));
      const room = floor - node.getBoundingClientRect().top - 8;
      const tight = node.scrollHeight > room;
      node.style.maxBlockSize = tight ? `${Math.max(160, room)}px` : "";
      node.style.overflowY = tight ? "auto" : "";
    }
    (menuItems(menu.current)[0] ?? menuStops(menu.current)[0] ?? menu.current)?.focus({ preventScroll: true });
    const outside = (event: PointerEvent) => { if (!wrapper.current?.contains(event.target as Node)) setOpen(false); };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);
  const close = (refocus = true) => { setOpen(false); if (refocus) button.current?.focus(); };
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const active = document.activeElement;
    // On a radio of the segmented control the keys work as in the toolbar's native radio group (QA 2026-11-21: in the
    // menu the arrows only moved focus and the choice stayed): every arrow moves the choice to its neighbour, and
    // Space or Enter chooses the focused radio. Up past the first radio or Down past the last one walks out of the
    // group to the menu items, so the file formats stay reachable without Tab (which closes the menu).
    if (active instanceof HTMLInputElement && active.type === "radio") {
      if (event.key === " " || event.key === "Enter") {
        event.preventDefault();
        active.click();
        return;
      }
      const step = ({ ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 } as Record<string, number>)[event.key];
      const group = radioGroup(menu.current, active);
      const index = group.indexOf(active);
      const vertical = event.key === "ArrowUp" || event.key === "ArrowDown";
      const leaves = vertical && (index + step < 0 || index + step >= group.length);
      if (step !== undefined && index >= 0 && group.length > 1 && !leaves) {
        event.preventDefault();
        const next = group[(index + step + group.length) % group.length];
        next.focus();
        next.click();
        return;
      }
    }
    const stops = menuStops(menu.current);
    // A focused radio stands for its group's stop even when it is not the chosen one.
    const onRadio = active instanceof HTMLInputElement && active.type === "radio";
    const here = onRadio ? stops.find((stop) => stop instanceof HTMLInputElement && stop.name === active.name) ?? active : active;
    const at = stops.indexOf(here as HTMLElement);
    const moves: Record<string, number> = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: stops.length - 1 };
    // A radio keeps Home/End for its group.
    if (event.key in moves && stops.length && !(onRadio && (event.key === "Home" || event.key === "End"))) {
      event.preventDefault();
      stops[(moves[event.key] + stops.length) % stops.length].focus();
    }
    if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); }
  };
  // Tab walks out of the menu, so the menu closes with it instead of swallowing the key and stranding focus.
  const onBlur = (event: FocusEvent<HTMLDivElement>) => {
    if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOpen(false);
  };
  return <div ref={wrapper} className={`menu-anchor ${align === "start" ? "start" : ""}`}>
    <button ref={button} type="button" className={iconOnly ? "icon-button" : `button ${variant}`}
      aria-label={iconOnly ? label : undefined} title={iconOnly ? label : undefined}
      aria-haspopup="menu" aria-expanded={open} aria-controls={open ? id : undefined}
      onClick={() => setOpen((value) => !value)}
      onKeyDown={(event) => { if (event.key === "ArrowDown" && !open) { event.preventDefault(); setOpen(true); } }}>
      {/* An icon-only trigger is a one-cell grid; an empty label span would push the icon off centre. */}
      {icon}{iconOnly ? null : <><span>{trigger}</span><ChevronDown size={16} strokeWidth={1.75} aria-hidden /></>}
    </button>
    {open ? <div ref={menu} id={id} role="menu" aria-label={label} tabIndex={-1} className="menu" onKeyDown={onKeyDown} onBlur={onBlur}>
      {children(() => close())}
    </div> : null}
  </div>;
}

export function MenuAction({ disabled = false, hint, danger = false, onSelect, children }: {
  readonly disabled?: boolean;
  readonly hint?: string;
  readonly danger?: boolean;
  readonly onSelect: () => void;
  readonly children?: ReactNode;
}) {
  // The label and hint are separate boxes, so their text would be read joined ("한글(HWPX)편집용"); the name keeps a
  // space between them.
  const name = hint && typeof children === "string" ? `${children} ${hint}` : undefined;
  return <button type="button" role="menuitem" tabIndex={-1} disabled={disabled} className={`menu-item ${danger ? "danger" : ""}`}
    aria-label={name} onClick={onSelect}>
    <span className="menu-item-text">{children}</span>
    {hint ? <span className="menu-item-hint">{hint}</span> : null}
  </button>;
}

/** One toast at a time (5.11): an outcome that is not visible in place, four seconds, or until dismissed. */
export function Toast({ message, action, onDismiss }: {
  readonly message: string | null;
  readonly action?: { readonly label: string; readonly run: () => void };
  readonly onDismiss: () => void;
}) {
  // Callers pass a fresh arrow each render; the timer follows the message, so a re-render cannot restart it.
  const dismiss = useRef(onDismiss);
  dismiss.current = onDismiss;
  const timed = Boolean(message) && !action;
  // biome-ignore lint/correctness/useExhaustiveDependencies: a new message restarts the four seconds.
  useEffect(() => {
    if (!timed) return;
    const timer = setTimeout(() => dismiss.current(), 4000);
    return () => clearTimeout(timer);
  }, [message, timed]);
  if (!message) return null;
  return <div className="toast" role="status">
    <CircleCheck size={20} strokeWidth={1.75} aria-hidden className="toast-icon" />
    <span>{message}</span>
    {action ? <button type="button" className="toast-action" onClick={action.run}>{action.label}</button> : null}
    <button type="button" className="icon-button toast-close" aria-label="알림 닫기" onClick={onDismiss}><X size={16} strokeWidth={1.75} aria-hidden /></button>
  </div>;
}
