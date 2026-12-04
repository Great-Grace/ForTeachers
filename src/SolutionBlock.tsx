import { useEffect, useRef } from "react";
import { Lock, LockOpen, Pencil, Sparkles, Trash2 } from "lucide-react";
import { Button, IconButton } from "./ui";
import { Badge, StatusBadge } from "./controls";
import type { BlockProposal, DocBlock } from "./harness-contracts";
import { CATEGORY_LABELS, KIND_LABELS, diagramCaption } from "./doc-blocks";
import { DiagramImage, MathText, RichText } from "./DocBlocks";
import type { AssetUrl } from "./DocBlocks";
import { BlockAssist } from "./BlockAssist";

export type BlockAssistSource = {
  unavailableReason: string | null;
  request: (blockId: string, instruction: string) => Promise<BlockProposal>;
  /** A proposal taken or refused, for the feedback record (ADR-012); fire-and-forget. */
  decide?: (blockId: string, instruction: string, accepted: boolean) => void;
} | null;

const FIGURE_CAPTIONS = {
  scene: "풀이의 좌표로 그리고, 표시한 길이·각·점을 좌표로 검산한 그림이에요.",
  source: "풀이에 쓰이는 문제의 그림을 다시 보여 줘요.",
  function_graph: "풀이로 구한 함수식에서 그린 그래프예요.",
} as const;

/** One block of the explanation, shown either read-only with its toolbar or as the fields being edited. */
export function SolutionBlock({
  block, stepNumber, editing, disabled, assets, assist, mustSave, assisting, stepCount,
  onPatch, onStartEdit, onFinishEdit, onCancelEdit, onToggleLock, onToggleAssist, onCloseAssist, onDeleteStep, onDeleteFigure,
}: {
  readonly block: DocBlock;
  /** 1-based position among step blocks; null for every other kind. */
  readonly stepNumber: number | null;
  readonly editing: boolean;
  readonly disabled: boolean;
  /** Where the problem's own figures are served, for a figure block that shows one again. */
  readonly assets?: AssetUrl;
  readonly assist: BlockAssistSource;
  readonly mustSave: boolean;
  /** The AI assist panel is open under this block. */
  readonly assisting: boolean;
  /** How many step blocks the explanation has; the last step cannot be deleted. */
  readonly stepCount: number;
  readonly onPatch: (patch: Partial<DocBlock>) => void;
  readonly onStartEdit: () => void;
  readonly onFinishEdit: () => void;
  readonly onCancelEdit: () => void;
  readonly onToggleLock: () => void;
  readonly onToggleAssist: () => void;
  readonly onCloseAssist: () => void;
  readonly onDeleteStep: () => void;
  readonly onDeleteFigure: () => void;
}) {
  const locked = Boolean(block.locked);
  const isStep = block.kind === "step";
  const teacherOnly = block.edition === "teacher";
  const heading = isStep ? `풀이 ${stepNumber}` : KIND_LABELS[block.kind];
  const assistable = block.kind !== "answer" && block.kind !== "figure" && Boolean(assist) && Boolean(block.id);
  const kindClass = `solution-block block-${block.kind}${teacherOnly ? " teacher-only" : ""}${locked ? " locked" : ""}`;

  // Opening the edit swaps the toolbar for the form and closing it swaps back, so the pressed button is gone either
  // way: focus follows into the first field, and back out to 고치기 (QA E2).
  const section = useRef<HTMLElement>(null);
  const wasEditing = useRef(editing);
  useEffect(() => {
    if (editing === wasEditing.current) return;
    wasEditing.current = editing;
    const active = document.activeElement;
    // Closing because another block's edit opened leaves the keyboard there.
    if (!editing && active && active !== document.body && !section.current?.contains(active)) return;
    section.current?.querySelector<HTMLElement>(editing ? "input, textarea" : ".block-toolbar button:not(:disabled)")?.focus();
  }, [editing]);

  // biome-ignore lint/a11y/noStaticElementInteractions: Escape and Cmd+Enter act on the whole block being edited
  if (editing) return <section ref={section} className={`${kindClass} editing`} data-block-id={block.id ?? undefined}
    onKeyDown={(event) => {
      if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); onCancelEdit(); }
      if ((event.metaKey || event.ctrlKey) && event.key === "Enter") { event.preventDefault(); onFinishEdit(); }
    }}>
    <div className="block-head"><span className="doc-kind">{heading} 편집</span></div>
    {isStep ? <label className="field">단계 제목<input value={block.heading ?? ""} disabled={disabled}
      onChange={(event) => onPatch({ heading: event.target.value })} /></label> : null}
    <label className="field">{block.kind === "answer" ? "정답" : "설명"}
      <textarea className="grow-field" value={block.body} disabled={disabled}
        onInput={(event) => {
          const node = event.currentTarget;
          node.style.height = "auto";
          node.style.height = `${node.scrollHeight + 2}px`;
        }}
        onChange={(event) => onPatch({ body: event.target.value })} />
    </label>
    {isStep || block.kind === "mistake" ? <>
      <label className="field">수식<textarea className="math-input" rows={2} value={block.latex ?? ""} disabled={disabled}
        onChange={(event) => onPatch({ latex: event.target.value || null })} /></label>
      {block.latex ? <div className="math-preview"><span className="field-hint">미리보기</span><MathText value={block.latex} /></div> : null}
      {/* The examples are syntax to type, so they are code, not math to render (and not leaked LaTeX). */}
      <p className="field-hint"><code>{"\\frac{1}{2}"}</code>, <code>x^2</code>처럼 적고 미리보기로 확인해 주세요.</p>
    </> : null}
    <div className="block-edit-actions">
      <Button onClick={onFinishEdit}>완료</Button>
      <Button variant="quiet" onClick={onCancelEdit}>취소</Button>
    </div>
  </section>;

  return <section ref={section} className={kindClass} data-block-id={block.id ?? undefined}>
    <div className="block-head">
      <span className="doc-kind">{heading}</span>
      {teacherOnly && block.kind !== "teacher_note" ? <Badge>교사용</Badge> : null}
      {block.edited ? <Badge tone="info">수정됨</Badge> : null}
      {locked ? <StatusBadge status="locked" /> : null}
      <span className="block-toolbar">
        {locked ? null : <IconButton label={`${heading} 고치기`} disabled={disabled} onClick={onStartEdit}>
          <Pencil size={16} strokeWidth={1.75} aria-hidden /></IconButton>}
        {!locked && assistable ? <IconButton label={`${heading} AI에게 고쳐 달라고 하기`} disabled={disabled}
          aria-expanded={assisting} onClick={onToggleAssist}>
          <Sparkles size={16} strokeWidth={1.75} aria-hidden /></IconButton> : null}
        <IconButton label={locked ? `${heading} 잠금 해제` : `${heading} 잠그기`} disabled={disabled} aria-pressed={locked}
          onClick={onToggleLock}>{locked ? <LockOpen size={16} strokeWidth={1.75} aria-hidden /> : <Lock size={16} strokeWidth={1.75} aria-hidden />}</IconButton>
        {isStep ? <IconButton label={`${heading} 삭제`} disabled={disabled || locked || stepCount < 2}
          onClick={onDeleteStep}><Trash2 size={16} strokeWidth={1.75} aria-hidden /></IconButton> : null}
      </span>
    </div>
    {isStep && block.heading ? <h3 className="block-heading"><RichText text={block.heading} /></h3> : null}
    {block.kind === "answer"
      ? <div className="answer-box"><div className="answer-body">{block.body ? <RichText text={block.body} /> : <span className="muted">정답을 적어 주세요.</span>}</div></div>
      : block.kind === "figure" && block.diagram
        ? <><DiagramImage diagram={block.diagram} assets={assets} />
          {diagramCaption(block.diagram)
            ? <p className="block-caption stage-caption">{diagramCaption(block.diagram)}</p> : null}
          <p className="block-caption">{FIGURE_CAPTIONS[block.diagram.kind]}</p>
          <Button className="block-figure-delete" variant="quiet" disabled={disabled || locked}
            onClick={onDeleteFigure}><Trash2 size={16} strokeWidth={1.75} aria-hidden />그림 삭제</Button></>
        : block.kind === "mistake"
          ? <>{block.category ? <Badge tone="warning">{CATEGORY_LABELS[block.category]}</Badge> : null}
            {block.body ? <div className="block-prose"><RichText text={block.body} /></div> : null}
            {block.latex ? <div className="wrong-example"><span className="wrong-label">틀린 예</span><MathText value={block.latex} /></div> : null}</>
          : <>{block.body ? <div className="block-prose"><RichText text={block.body} /></div> : null}
            {block.latex ? <MathText value={block.latex} /> : null}</>}
    {assisting && assist && block.id && !locked ? <BlockAssist block={block} disabled={disabled}
      unavailableReason={mustSave ? "저장한 뒤 AI 제안을 받을 수 있어요." : assist.unavailableReason}
      onRequest={(instruction) => assist.request(block.id ?? "", instruction)}
      onAccept={(proposal) => onPatch({ heading: proposal.heading ?? block.heading, body: proposal.body })}
      onDecide={assist.decide ? (accepted, instruction) => assist.decide?.(block.id ?? "", instruction, accepted) : undefined}
      onClose={onCloseAssist} /> : null}
  </section>;
}
