import { useEffect, useRef } from "react";
import { Download, History } from "lucide-react";
import { depthLabels } from "./catalog";
import { canExport, exportNote, printable, problemLabel } from "./worksheet-rules";
import { railPreview } from "./doc-blocks";
import { Badge, Menu, MenuAction, MISSED_WORDS, MissedBadge, Segmented, StatusBadge } from "./controls";
import { Button } from "./ui";
import { FigureStrip, RichText, assetUrl } from "./DocBlocks";
import { ProblemTables } from "./ProblemLayout";
import { SolutionEditor } from "./document";
import { PdfPreview } from "./PdfPreview";
import { VersionHistory } from "./VersionHistory";
import { MethodsPanel } from "./MethodsPanel";
import { reportAssistDecision } from "./assistFeedback";
import type { ViewProps } from "./worksheet-stage";

// The hint says what the file is for; the label already names the program, so it never repeats it (QA V).
const EXPORT_FORMATS = [
  { id: "pdf", label: "PDF", hint: "인쇄용" },
  { id: "hwpx", label: "한글(HWPX)", hint: "편집용" },
  { id: "docx", label: "Word(DOCX)", hint: "편집용" },
  { id: "markdown", label: "Markdown", hint: "텍스트" },
] as const;

export type DocumentViewProps = Pick<ViewProps,
  "worksheet" | "savedWorksheet" | "selected" | "locked" | "editLocked" | "generating" | "missed" | "dirty" | "preview" | "edition" | "capabilities"
  | "onEditionChange" | "onPreview" | "onSelect" | "onProblemChange" | "onExport" | "onStage" | "history" | "onHistory" | "onRestore" | "onRequestRevision" | "onGenerate" | "onToast">;

export function DocumentView({ worksheet, savedWorksheet, selected, locked, editLocked, generating, missed, dirty, preview, edition, capabilities, onEditionChange, onPreview, onSelect, onProblemChange, onExport, onStage, history, onHistory, onRestore, onRequestRevision, onGenerate, onToast }: DocumentViewProps) {
  const exportable = canExport(worksheet);
  const original = savedWorksheet?.problems.find((problem) => problem.id === selected?.id)?.solution;
  const current = selected?.solution;
  const mustSave = Boolean(current && (!original || JSON.stringify([current.title, current.summary, current.steps, current.finalAnswer])
    !== JSON.stringify([original.title, original.summary, original.steps, original.finalAnswer])));
  // A file takes every approved problem and prints the rest without an explanation; the menu says how many before
  // the download, or why there is none yet (QA 2026-11-08).
  const missing = worksheet.problems.filter((problem) => !printable(problem));
  const note = exportNote(worksheet);
  const showFirstMissing = () => { onSelect(missing[0]?.id ?? null); onPreview(false); };
  // After an approval, the next problem in order that still waits for one (wrapping to the start).
  const at = worksheet.problems.findIndex((problem) => problem.id === selected?.id);
  const nextToReview = [...worksheet.problems.slice(at + 1), ...worksheet.problems.slice(0, Math.max(0, at))]
    .find((problem) => problem.solution && problem.solution.status !== "approved");
  // 다음 검토할 문항 replaces itself with the next problem's approve button, so the keyboard moves to that problem's
  // statement instead of falling to the page (QA E2).
  const paper = useRef<HTMLDivElement>(null);
  const focusNext = useRef(false);
  // biome-ignore lint/correctness/useExhaustiveDependencies: the new selection is the trigger.
  useEffect(() => {
    if (!focusNext.current) return;
    focusNext.current = false;
    paper.current?.querySelector<HTMLElement>(".editor-problem")?.focus();
  }, [selected?.id]);
  return <section className="document-workspace" aria-labelledby="document-stage-heading">
    <h2 className="sr-only" id="document-stage-heading" tabIndex={-1}>해설 편집</h2>
    <div className="document-toolbar">
      <Segmented label="해설지 보기" value={preview ? "preview" : "edit"}
        options={[{ value: "edit", label: "편집" }, { value: "preview", label: "미리보기" }]}
        onChange={(value) => onPreview(value === "preview")} />
      <div className="cluster">
        <Button variant="quiet" disabled={locked} aria-pressed={history} onClick={() => onHistory(!history)}>
          <History size={20} strokeWidth={1.75} aria-hidden />판본 기록</Button>
        <Menu label="내보내기" trigger="내보내기" variant="secondary" icon={<Download size={20} strokeWidth={1.75} aria-hidden />}>
          {(close) => <>
            {/* The segmented control already carries the name 판본; the visible heading is decoration (QA C). */}
            <span className="menu-heading" aria-hidden="true">판본</span>
            <div className="menu-choice">
              <Segmented label="판본" value={edition} onChange={onEditionChange}
                options={[{ value: "teacher", label: "교사용" }, { value: "student", label: "학생용" }]} />
            </div>
            <span className="menu-heading">파일</span>
            {EXPORT_FORMATS.map((format) => <MenuAction key={format.id} disabled={locked || !exportable} hint={format.hint}
              onSelect={() => { close(); onExport(format.id); }}>{format.label}</MenuAction>)}
            {note ? <p className="menu-note">
              {note}
              <Button variant="quiet" onClick={() => { close(); showFirstMissing(); }}>확인할 문항 보기</Button>
            </p> : null}
          </>}
        </Menu>
      </div>
    </div>
    {history ? <VersionHistory key={(savedWorksheet ?? worksheet).revision} worksheet={savedWorksheet ?? worksheet} disabled={locked} dirty={dirty}
      onRestore={onRestore} onClose={() => onHistory(false)} /> : null}
    {preview ? <PdfPreview worksheet={worksheet} edition={edition} onEditionChange={onEditionChange}
      onExport={() => onExport("pdf")} /> : <div className="list-detail document-detail">
      <nav className="problem-rail" aria-label="해설 문항">{worksheet.problems.map((item) => {
        // A problem that failed shows it at once, while the rest are still being made (QA 2026-11-08).
        const failure = item.solution ? undefined : missed[item.id];
        const status = item.solution?.status === "approved" ? <StatusBadge status="approved" />
          : item.solution ? <StatusBadge status="draft" />
          : failure ? <MissedBadge cause={failure.cause} />
          : generating ? <StatusBadge status="generating" />
          : <Badge>해설 없음</Badge>;
        return <button type="button" key={item.id} className={`problem-item ${selected?.id === item.id ? "selected" : ""}`}
          aria-current={selected?.id === item.id ? "true" : undefined}
          // The spoken name says what the badge shows, a failure's reason included (UC-E03).
          aria-label={`${problemLabel(item)} 문항, ${item.solution?.status === "approved" ? "승인됨" : item.solution ? "검토할 초안" : failure ? MISSED_WORDS[failure.cause] : generating ? "만드는 중" : "해설 없음"}`}
          onClick={() => onSelect(item.id)}>
          <span className="problem-item-heading">
            <span>{problemLabel(item)}</span>
            {item.solution?.depth ? <span className="rail-meta">{depthLabels[item.solution.depth]}</span> : null}
          </span>
          {status}
          <span className="problem-item-text"><RichText text={railPreview(item.text)} /></span></button>;
      })}</nav>
      <div className="editor-paper" ref={paper}>{selected ? <>
        <section className="editor-problem" aria-label={`${problemLabel(selected)} 문제`} tabIndex={-1}><span className="doc-kind">{problemLabel(selected)} 문제</span><RichText text={selected.text} /></section>
        <ProblemTables problem={selected} />
        <FigureStrip worksheetId={worksheet.id} problem={selected} />
        <SolutionEditor
          problem={selected}
          assets={assetUrl(worksheet.id, selected.id)}
          onChange={onProblemChange}
          disabled={editLocked}
          pending={generating}
          missed={selected.solution ? undefined : missed[selected.id]}
          mustSave={mustSave}
          onGenerate={capabilities.generation && worksheet.audience !== "auto" && !generating ? onGenerate : undefined}
          onNext={nextToReview ? () => { focusNext.current = true; onSelect(nextToReview.id); } : undefined}
          onCheckFigure={() => { onSelect(selected.id); onStage("problems"); }}
          methods={selected.solution?.generationId && onToast ? <MethodsPanel worksheetId={worksheet.id} problemId={selected.id}
            generationId={selected.solution.generationId} disabled={locked} onToast={onToast} /> : undefined}
          assist={{
            unavailableReason: !capabilities.generation
              ? (capabilities.reason ?? "AI 제안을 사용할 수 없어요.")
              : generating
                ? "모든 문항을 다 만든 뒤 AI 제안을 받을 수 있어요."
                : dirty
                  ? "저장한 뒤 AI 제안을 받을 수 있어요."
                  : null,
            request: (blockId, instruction) => onRequestRevision(selected.id, blockId, instruction),
            decide: (blockId, instruction, accepted) => void reportAssistDecision(worksheet.id, selected.id, blockId, instruction, accepted),
          }}
        /></> : <div className="editor-empty">
        <h2>해설할 문항이 없어요</h2>
        <p>문항을 추가하고 확인한 뒤 해설을 만들어 주세요.</p>
        <Button onClick={() => onStage("problems")}>문항 확인으로</Button></div>}</div></div>}
  </section>;
}
