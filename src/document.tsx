import type { Problem, Worksheet } from "./client";
import { changeSolution, figureFactsUnconfirmed, printedCopy } from "./worksheet-rules";
import { memo, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Pencil, Plus } from "lucide-react";
import { Button, IconButton } from "./ui";
import { AlertDialog, Badge, StatusBadge } from "./controls";
import type { DocBlock, Solution } from "./harness-contracts";
import { FRAME_NAMES, solutionDocument, withDocument } from "./doc-blocks";
import type { Edition } from "./doc-blocks";
import { PrintProblem, QuickAnswerTable, RichText } from "./DocBlocks";
import type { AssetUrl } from "./DocBlocks";
import { SolutionBlock } from "./SolutionBlock";
import type { BlockAssistSource } from "./SolutionBlock";
import { ProofReview, ReviewPanel, SourceReview } from "./SolutionReview";
import { SolutionEmpty, SolutionPending, blankSolution } from "./SolutionStates";
import type { Missed } from "./SolutionStates";
import "./styles/print-layout.css";
import "./styles/document.css";

/** What a block looked like when its edit began, so cancelling can put it back along with the approval it had. */
type EditingBlock = { index: number; block: DocBlock; solution: Solution; status: Solution["status"]; checks: Solution["checks"]; acknowledged: string[] };

/** A staged drawing is one figure in several frames: deleting any frame removes the whole set (same scene id
 * prefix), so a stray half-stage never stays behind. */
function withoutFigure(blocks: DocBlock[], index: number): DocBlock[] {
  const block = blocks[index];
  const staged = block?.kind === "figure" && block.diagram?.kind === "scene" && block.diagram.stages.length > 1;
  if (!staged) return blocks.filter((_block, at) => at !== index);
  const sceneId = block.id === "figure-scene" ? "figure-scene" : block.id?.startsWith("figure-scene-") ? "figure-scene" : block.id;
  const doomed = new Set(blocks.filter((other) => other.kind === "figure"
    && (other.id === sceneId || (sceneId != null && other.id?.startsWith(`${sceneId}-`)))).map((other) => other.id));
  if (doomed.size === 0) return blocks.filter((_block, at) => at !== index);
  return blocks.filter((other) => !doomed.has(other.id));
}

/** A new step goes right after the last existing step, or at the end when there is none. */
function withNewStep(blocks: DocBlock[]): DocBlock[] {
  const lastStep = blocks.reduce((at, block, index) => (block.kind === "step" ? index : at), -1);
  const newStep: DocBlock = { id: crypto.randomUUID(), kind: "step", edition: "both", heading: "추가 설명", body: "", latex: null, edited: true, locked: false };
  return lastStep >= 0 ? [...blocks.slice(0, lastStep + 1), newStep, ...blocks.slice(lastStep + 1)] : [...blocks, newStep];
}

export function SolutionEditor({ problem, onChange, disabled, pending = false, missed, mustSave, assist, onGenerate, onNext, onCheckFigure, assets, methods }: {
  readonly problem: Problem;
  /** The 풀이 방법 panel (ADR-012), shown between the blocks and the review; the stage decides whether there is one. */
  readonly methods?: ReactNode;
  /** Where the problem's own figures are served, for a figure block that shows one again. */
  readonly assets?: AssetUrl;
  readonly onChange: (problem: Problem) => void;
  readonly disabled: boolean;
  /** Explanations are being made: a problem without one is waiting for its draft. */
  readonly pending?: boolean;
  /** Why the last generation left this problem without a draft (a failure mid-job included: it shows at once). */
  readonly missed?: Missed;
  readonly mustSave: boolean;
  readonly onGenerate?: () => void;
  /** The next problem still to approve, offered once this one is approved. */
  readonly onNext?: () => void;
  /** Opens this problem's figure conditions on 문항 확인, for a draft made from facts not yet confirmed. */
  readonly onCheckFigure?: () => void;
  readonly assist: BlockAssistSource;
}) {
  const [editing, setEditing] = useState<EditingBlock | null>(null);
  const [assisting, setAssisting] = useState<number | null>(null);
  const [deleteStep, setDeleteStep] = useState<number | null>(null);
  const [deleteFigure, setDeleteFigure] = useState<number | null>(null);
  const [titleDraft, setTitleDraft] = useState<string | null>(null);
  // The deleted step took the pressed button with it, so the keyboard lands on the block now in its place (QA E2).
  const [focusBlock, setFocusBlock] = useState<string | null>(null);
  const editorRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if (focusBlock === null) return;
    const editor = editorRef.current;
    const section = [...editor?.querySelectorAll<HTMLElement>(".solution-block[data-block-id]") ?? []]
      .find((node) => node.dataset.blockId === focusBlock);
    const target = section?.querySelector<HTMLElement>(".block-toolbar button:not(:disabled)") ?? editor?.querySelector<HTMLElement>(".add-step");
    target?.focus();
    setFocusBlock(null);
  }, [focusBlock]);
  const solution = problem.solution;

  if (!solution && pending && !missed) return <SolutionPending />;
  if (!solution) return <SolutionEmpty missed={missed} disabled={disabled} onGenerate={onGenerate}
    onWrite={() => onChange({ ...problem, solution: blankSolution() })} />;

  const blocks = solutionDocument(solution);
  const checkIds = new Set(solution.checks.map((check) => check.id).filter(Boolean));
  const setSolution = (next: Solution) => onChange({ ...problem, solution: next });
  const updateBlocks = (next: DocBlock[]) => setSolution(changeSolution(withDocument(solution, next), {}));
  const patchBlock = (index: number, patch: Partial<DocBlock>) => {
    updateBlocks(blocks.map((block, at) => (at === index ? { ...block, ...patch, edited: true } : block)));
  };
  const toggleLock = (index: number) => {
    // Locking does not change the explanation, so status, checks and approval stay as they are.
    setSolution({ ...solution, document: blocks.map((block, at) => (at === index ? { ...block, locked: !block.locked } : block)) });
  };
  const startEdit = (index: number) => {
    const block = blocks[index];
    setEditing({ index, block, solution, status: solution.status, checks: solution.checks, acknowledged: solution.acknowledgedChecks });
    setTitleDraft(null);
  };
  const cancelEdit = () => {
    if (editing) {
      // Any edit drops the copied check notes (changeSolution), so those are left out of the comparison, and the
      // edited block is matched by id.
      const others = (source: Solution, list: DocBlock[]) => {
        const notes = new Set(source.checks.map((check) => check.id).filter(Boolean));
        return JSON.stringify(list.filter((block, at) => (editing.block.id ? block.id !== editing.block.id : at !== editing.index)
          && !(block.kind === "teacher_note" && block.id && notes.has(block.id))));
      };
      // Nothing else changed while the block was open: the solution goes back exactly as it was, so the worksheet
      // reads as saved again (UC-F02). Rebuilding it from the blocks would drop fields the editor does not carry.
      if (others(solution, blocks) === others(editing.solution, solutionDocument(editing.solution))) setSolution(editing.solution);
      else {
        const restored = withDocument(solution, blocks.map((block, at) => (at === editing.index ? editing.block : block)));
        setSolution({ ...restored, status: editing.status, checks: editing.checks, acknowledgedChecks: editing.acknowledged });
      }
    }
    setEditing(null);
  };
  const removeBlock = (index: number) => {
    const rest = blocks.filter((_block, at) => at !== index);
    updateBlocks(rest);
    // The block now at the deleted step's position, or the one before it; check notes are not on screen.
    const visible = rest.filter((block) => !(block.kind === "teacher_note" && block.id && checkIds.has(block.id)));
    const after = visible.find((block) => rest.indexOf(block) >= index) ?? visible.at(-1);
    setFocusBlock(after?.id ?? "");
  };

  const stepCount = blocks.filter((block) => block.kind === "step").length;
  const deleteFigureBlock = deleteFigure !== null ? blocks[deleteFigure] : undefined;
  const deleteFigureStages = deleteFigureBlock?.kind === "figure" && deleteFigureBlock.diagram?.kind === "scene"
    ? deleteFigureBlock.diagram.stages.length : 0;
  let stepNumber = 0;

  const commitTitle = () => {
    const next = titleDraft?.trim();
    setTitleDraft(null);
    if (next !== undefined && next !== solution.title) setSolution(changeSolution(solution, { title: next }));
  };

  return <section className="solution-editor" ref={editorRef}>
    <header className="solution-head">
      <div>
        {titleDraft === null
          ? <h2 className="solution-title">{solution.title ? <RichText text={solution.title} /> : "해설 제목 없음"}
            <IconButton label="해설 제목 고치기" disabled={disabled || solution.status === "approved"}
              onClick={() => setTitleDraft(solution.title)}><Pencil size={16} strokeWidth={1.75} aria-hidden /></IconButton></h2>
          /* biome-ignore lint/a11y/noAutofocus: the field replaces the heading the teacher just chose to edit */
          : <input className="solution-title-input" aria-label="해설 제목" value={titleDraft} maxLength={120} autoFocus
            onChange={(event) => setTitleDraft(event.target.value)}
            onBlur={commitTitle}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.nativeEvent.isComposing) { event.preventDefault(); commitTitle(); }
              if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); setTitleDraft(null); }
            }} />}
      </div>
      <div className="cluster">
        {solution.status === "approved" ? <StatusBadge status="approved" /> : <StatusBadge status="draft" />}
        {solution.verification === "verified" ? <StatusBadge status="verified" />
          : solution.verification === "cross_checked" ? <StatusBadge status="crossChecked" />
          : solution.verification === "needs_review" ? <Badge tone="warning">교사 검토 필요</Badge>
          // No automatic check stands behind it (the teacher wrote it): 미검증, also once approved (5.5, UC-E04).
          : <StatusBadge status="unverified" />}
      </div>
    </header>

    <div className="doc-blocks">
      {blocks.map((block, index) => {
        // Notes copied from verification checks are listed once, under the review panel.
        if (block.kind === "teacher_note" && block.id && checkIds.has(block.id)) return null;
        if (block.kind === "step") stepNumber += 1;
        return <SolutionBlock key={block.id ?? index} block={block} stepNumber={block.kind === "step" ? stepNumber : null}
          editing={editing?.index === index} disabled={disabled} assets={assets} assist={assist} mustSave={mustSave}
          assisting={assisting === index} stepCount={stepCount}
          onPatch={(patch) => patchBlock(index, patch)}
          onStartEdit={() => startEdit(index)}
          onFinishEdit={() => setEditing(null)}
          onCancelEdit={cancelEdit}
          onToggleLock={() => toggleLock(index)}
          onToggleAssist={() => setAssisting(assisting === index ? null : index)}
          onCloseAssist={() => setAssisting(null)}
          onDeleteStep={() => setDeleteStep(index)}
          onDeleteFigure={() => setDeleteFigure(index)} />;
      })}
    </div>

    <Button className="add-step" variant="quiet" disabled={disabled} onClick={() => updateBlocks(withNewStep(blocks))}>
      <Plus size={20} strokeWidth={1.75} aria-hidden />풀이 단계 추가</Button>

    {methods}

    <SourceReview solution={solution} disabled={disabled} onSolution={setSolution} />
    <ProofReview solution={solution} disabled={disabled} onSolution={setSolution} />

    <ReviewPanel solution={solution} disabled={disabled} mustSave={mustSave} onNext={onNext} onCheckFigure={onCheckFigure}
      figureUnconfirmed={figureFactsUnconfirmed(problem)} onSolution={setSolution} />

    <AlertDialog open={deleteStep !== null} tone="danger" title="이 단계를 삭제할까요?"
      description="이 단계의 설명과 수식이 해설에서 빠져요."
      confirmLabel="이 단계 삭제" onCancel={() => setDeleteStep(null)}
      onConfirm={() => { if (deleteStep !== null) removeBlock(deleteStep); setDeleteStep(null); }} />
    <AlertDialog open={deleteFigure !== null} tone="danger" title="이 그림을 삭제할까요?"
      description={deleteFigureStages > 1
        ? `이 그림은 ${deleteFigureStages}단계로 나뉘어 있어요. 단계 그림을 모두 삭제해요.`
        : "해설에서 이 그림이 빠져요."}
      confirmLabel="그림 삭제" onCancel={() => setDeleteFigure(null)}
      onConfirm={() => {
        if (deleteFigure !== null) {
          // The pressed 그림 삭제 left with the figure; the keyboard lands on the block now in its place (UC-F06).
          const rest = withoutFigure(blocks, deleteFigure);
          updateBlocks(rest);
          const after = rest[Math.min(deleteFigure, rest.length - 1)];
          setFocusBlock(after?.id ?? "");
        }
        setDeleteFigure(null);
      }} />
  </section>;
}

/** The print copy is mounted (hidden) whenever the sheet is exportable; it re-renders its KaTeX and figures only
 * when the worksheet or edition changes, not on every toast or drawer of the app around it. Like the files, it
 * prints approved explanations only and every other problem as 해설 없음. */
export const PrintDocument = memo(function PrintDocument({ worksheet: open, edition = "teacher" }: {
  readonly worksheet: Worksheet;
  readonly edition?: Edition;
}) {
  const worksheet = useMemo(() => printedCopy(open), [open]);
  const editionLabel = edition === "teacher" ? "교사용" : "학생용";
  const frameName = FRAME_NAMES[worksheet.frame] ?? worksheet.frame;
  // The header's check badge speaks for the explanations that print (a 해설 없음 problem has none to claim).
  const printed = worksheet.problems.flatMap((p) => p.solution ? [p.solution] : []);
  const verified = printed.length > 0 && printed.every(
    (solution) => solution.verification === "verified" || solution.verification === "cross_checked",
  );
  const metaExtra = edition === "teacher" && verified ? " · 답과 단계 수식 자동 검산" : "";
  const meta = `${editionLabel} · ${frameName}${metaExtra}`;
  return (
    <article className="print-document ft-print-root" aria-label="해설지 미리보기">
      <header className="ft-print-header">
        <h1 className="ft-print-title">{worksheet.title}</h1>
        <p className="ft-print-meta">{meta}</p>
      </header>
      <div className="ft-print-body">
        {worksheet.problems.map((problem) => (
          <PrintProblem key={problem.id} problem={problem} edition={edition} />
        ))}
        <QuickAnswerTable problems={worksheet.problems} />
      </div>
    </article>
  );
});
