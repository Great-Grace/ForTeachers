import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { LoaderCircle, X } from "lucide-react";
import type { BlockProposal, DocBlock } from "./harness-contracts";
import { ApiError } from "./api-transport";
import { RichText } from "./DocBlocks";
import { mathSegments } from "./math";
import { Button, IconButton } from "./ui";
import "./styles/assist.css";

const QUICK_INSTRUCTIONS = ["더 쉽게", "더 짧게", "이유를 더 자세히"] as const;

/** Words of the prose, each $math$ segment kept whole: splitting a formula at its spaces left raw "$2x" pieces. */
function words(text: string): string[] {
  return mathSegments(text).flatMap((segment) => (segment.math ? [`$${segment.value}$`] : segment.value.split(/(\s+)/))).filter(Boolean);
}

/** Words that only appear on one side; whitespace and math tokens stay whole (5.9). */
function changedWords(text: string, other: string) {
  const otherWords = new Set(words(other));
  return words(text).map((value) => ({ value, changed: value.trim().length > 0 && !otherWords.has(value) }));
}

function ComparedText({ text, other }: { readonly text: string; readonly other: string }) {
  return <>{changedWords(text, other).map((part, index) => part.changed
    // biome-ignore lint/suspicious/noArrayIndexKey: the parts are a positional split of one string
    ? <mark className="changed" key={index}><RichText text={part.value} /></mark>
    // biome-ignore lint/suspicious/noArrayIndexKey: as above
    : <span key={index}><RichText text={part.value} /></span>)}</>;
}

/** The AI revision panel: a popover anchored to a block on wide, a bottom sheet on compact (5.9). */
export function BlockAssist({ block, disabled, unavailableReason, onRequest, onAccept, onDecide, onClose }: {
  readonly block: DocBlock;
  readonly disabled: boolean;
  readonly unavailableReason: string | null;
  readonly onRequest: (instruction: string) => Promise<BlockProposal>;
  readonly onAccept: (proposal: BlockProposal) => void;
  /** 제안 적용 or 거절 pressed, with the instruction the proposal answered (ADR-012); closing the panel is neither. */
  readonly onDecide?: (accepted: boolean, instruction: string) => void;
  readonly onClose: () => void;
}) {
  const [instruction, setInstruction] = useState("");
  const [loading, setLoading] = useState(false);
  const [proposal, setProposal] = useState<BlockProposal | null>(null);
  // The field may be edited after the proposal arrived; the decision names the instruction that produced it.
  const [asked, setAsked] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [outdated, setOutdated] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  // A proposal arrives below the instruction field; the panel scrolls to its start, so 제안 적용 is never pressed on
  // a comparison the teacher has not seen (UC-G02).
  const proposalTop = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const scroller = panel.current;
    const start = proposalTop.current;
    if (!proposal || !scroller || !start) return;
    scroller.scrollTop += start.getBoundingClientRect().top - scroller.getBoundingClientRect().top;
  }, [proposal]);
  const field = useRef<HTMLTextAreaElement>(null);
  const latestBlock = useRef(block);
  latestBlock.current = block;
  // The popover is anchored to the button that opened it and kept inside the viewport; below when it fits, above
  // when it does not, with an internal scroll instead of running past the bottom edge (F8). Compact uses the sheet.
  const [placement, setPlacement] = useState<{ top: number; left: number; width: number; maxHeight: number } | null>(null);

  useLayoutEffect(() => {
    const element = panel.current;
    if (!element) return;
    const place = () => {
      if (!window.matchMedia?.("(min-width: 681px)").matches) { setPlacement(null); return; }
      const blockElement = element.closest(".solution-block");
      const anchorElement = blockElement?.querySelector<HTMLElement>('.block-toolbar [aria-expanded="true"]')
        ?? blockElement?.querySelector<HTMLElement>(".block-head");
      if (!anchorElement) return;
      const anchor = anchorElement.getBoundingClientRect();
      const margin = 12;
      const gap = 8;
      const width = Math.min(400, window.innerWidth - margin * 2);
      const below = window.innerHeight - anchor.bottom - gap - margin;
      const above = anchor.top - gap - margin;
      const flip = below < 280 && above > below;
      // Never taller than the window (200% zoom leaves about 450px), so 제안 적용 stays reachable (UC-G01).
      const maxHeight = Math.min(window.innerHeight - margin * 2, Math.max(220, Math.min(560, flip ? above : below)));
      const left = Math.max(margin, Math.min(anchor.right - width, window.innerWidth - margin - width));
      const top = flip
        ? Math.max(margin, anchor.top - gap - maxHeight)
        : Math.max(margin, Math.min(anchor.bottom + gap, window.innerHeight - maxHeight - margin));
      setPlacement((current) => (current && current.top === top && current.left === left
        && current.width === width && current.maxHeight === maxHeight ? current : { top, left, width, maxHeight }));
    };
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, []);

  // Callers pass a fresh arrow each render; the open/close effect must run once, not on every keystroke.
  const close = useRef(onClose);
  close.current = onClose;

  // The panel is a dialog: focus enters it on open (the instruction field, or the close button while the field is
  // disabled) and goes back to the toolbar button that opened it on close, however it closes (QA E3).
  useEffect(() => {
    const element = panel.current;
    const trigger = element?.closest(".solution-block")?.querySelector<HTMLElement>('.block-toolbar [aria-expanded="true"]') ?? null;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const first = field.current && !field.current.disabled ? field.current : element?.querySelector<HTMLElement>("button");
    first?.focus();
    const outside = (event: PointerEvent) => {
      if (!panel.current?.contains(event.target as Node)) close.current();
    };
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") { event.stopPropagation(); close.current(); } };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", onKey);
      const active = document.activeElement;
      const lost = !active || active === document.body || Boolean(element?.contains(active));
      const target = trigger?.isConnected ? trigger : opener?.isConnected ? opener : null;
      if (lost) target?.focus();
    };
  }, []);

  const request = async () => {
    const trimmed = instruction.trim();
    if (!trimmed || loading || disabled || unavailableReason) return;
    const snapshot = { heading: block.heading, body: block.body };
    setLoading(true); setError(null); setOutdated(false);
    try {
      const result = await onRequest(trimmed);
      if (latestBlock.current.body !== snapshot.body || latestBlock.current.heading !== snapshot.heading) {
        setProposal(null); setOutdated(true); return;
      }
      setProposal(result);
      setAsked(trimmed);
    } catch (cause) {
      setError(cause instanceof ApiError || cause instanceof Error
        ? cause.message || "요청을 처리하지 못했어요."
        : "요청을 처리하지 못했어요.");
    } finally {
      setLoading(false);
    }
  };

  const unavailable = Boolean(unavailableReason) || disabled;
  const headingChanged = Boolean(proposal && proposal.heading !== null && proposal.heading !== block.heading);

  return <div ref={panel} className="block-assist" role="dialog" aria-label="AI에게 고쳐 달라고 하기"
    style={placement ? {
      position: "fixed", top: placement.top, left: placement.left, right: "auto", bottom: "auto",
      inlineSize: placement.width, maxBlockSize: placement.maxHeight,
    } : undefined}>
    <span className="sheet-grabber" aria-hidden="true" />
    <header className="assist-head"><strong>AI에게 고쳐 달라고 하기</strong>
      <IconButton label="AI 제안 닫기" onClick={onClose}><X size={20} strokeWidth={1.75} aria-hidden /></IconButton></header>
    {unavailable ? <p className="assist-info">{unavailableReason ?? "지금은 제안을 받을 수 없어요."}</p> : null}
    <label className="field">지시문
      <textarea ref={field} value={instruction} maxLength={300} rows={2} disabled={unavailable || loading}
        placeholder="예: 중학생이 이해하기 쉽게 두 문장으로…"
        onChange={(event) => { setInstruction(event.target.value); setOutdated(false); }} />
    </label>
    <div className="quick-instructions">{QUICK_INSTRUCTIONS.map((text) => <button type="button" key={text} className="quick-btn"
      disabled={unavailable || loading} onClick={() => { setInstruction(text); setOutdated(false); }}>{text}</button>)}</div>
    <Button variant={proposal ? "secondary" : "primary"} disabled={unavailable || loading || !instruction.trim()} aria-busy={loading || undefined}
      onClick={() => void request()}>
      {loading ? <LoaderCircle size={16} strokeWidth={1.75} aria-hidden className="spin" /> : null}{proposal ? "다시 받기" : "제안 받기"}</Button>
    {outdated ? <p className="assist-outdated" role="alert">그 사이 블록이 바뀌어 제안을 버렸어요. 다시 요청해 주세요.</p> : null}
    {error ? <p className="assist-error" role="alert">{error}</p> : null}
    {proposal ? <div className="assist-proposal" ref={proposalTop}>
      {headingChanged ? <div className="assist-compare">
        <span className="assist-compare-label">단계 제목</span>
        <div className="compare-grid">
          <div className="compare-pane"><span className="compare-label">지금</span><div className="compare-body">{block.heading ? <RichText text={block.heading} /> : "(없음)"}</div></div>
          <div className="compare-pane"><span className="compare-label">AI 제안</span><div className="compare-body"><mark className="changed"><RichText text={proposal.heading ?? ""} /></mark></div></div>
        </div>
      </div> : null}
      <div className="assist-compare">
        <span className="assist-compare-label">본문</span>
        <div className="compare-grid">
          <div className="compare-pane"><span className="compare-label">지금</span><div className="compare-body"><RichText text={block.body} /></div></div>
          <div className="compare-pane"><span className="compare-label">AI 제안</span><div className="compare-body">
            <ComparedText text={proposal.body} other={block.body} /></div></div>
        </div>
      </div>
      <p className="assist-note">적용하면 저장할 때 다시 검산해요.</p>
      <div className="assist-actions">
        <Button variant="primary" onClick={() => { onDecide?.(true, asked); onAccept(proposal); onClose(); }}>제안 적용</Button>
        {/* 거절 removes itself with the proposal; the keyboard goes back to the instruction field, not the page. */}
        <Button variant="quiet" onClick={() => { onDecide?.(false, asked); setProposal(null); field.current?.focus(); }}>거절</Button>
      </div>
    </div> : null}
  </div>;
}
