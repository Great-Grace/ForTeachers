import { useEffect, useRef, useState } from "react";
import { FileText, Plus } from "lucide-react";
import { keepNumberRun, newProblem, nextProblemNumber, problemLabel } from "./worksheet-rules";
import type { Problem, Worksheet } from "./client";
import { AlertDialog, Segmented } from "./controls";
import { Button, Notice } from "./ui";
import { UPLOAD_ACCEPT, UploadWell } from "./UploadWell";
import { sampleFile } from "./sample";
import { pageRange, unreadPages, UPLOAD_LABEL } from "./worksheet-stage";
import type { ViewProps } from "./worksheet-stage";
import { ProblemGrid, ProblemRail } from "./ProblemList";
import { ProblemReview } from "./ProblemReview";
import { TranscribeAction } from "./TranscribeAction";

// Parts of this stage live in their own modules; their names stay importable from here.
export { emptyNeedsText, officeKind, pageRange, sourceUnread, unreadPages } from "./worksheet-stage";
export { FIX_LABEL } from "./ProblemReview";
export { BAND_ZOOM_CAP, bandWidthShare } from "./SourcePage";
export { shorten } from "./FigureSection";

type SkippedForm = NonNullable<NonNullable<Worksheet["source"]>["skippedForm"]>;

/** The uploaded file's row: its name and size, what was left out of it, and the way to replace it. */
function SourceRow({ source, locked, onReplace }: {
  readonly source: NonNullable<Worksheet["source"]>;
  readonly locked: boolean;
  readonly onReplace: () => void;
}) {
  const skippedForm: SkippedForm | null = source.skippedForm ?? null;
  return <div className="source-row">
    <FileText size={20} strokeWidth={1.75} aria-hidden className="source-row-icon" />
    <span className="source-row-text"><strong>{source.name}</strong>
      <span className="source-row-meta">{source.pageCount}쪽</span>
      {skippedForm ? <span className="source-row-note">{`${skippedForm.kept}과 ${skippedForm.skipped}이 함께 든 파일이에요. 같은 문항이라 ${skippedForm.kept}만 읽고, ${skippedForm.skipped}(${pageRange(skippedForm.pages)}쪽)은 넣지 않았어요. ${skippedForm.skipped}이 필요하면 그 쪽만 따로 올려 주세요.`}</span> : null}</span>
    <Button variant="quiet" disabled={locked} onClick={onReplace}>다른 파일로 바꾸기</Button>
  </div>;
}

/** The count beside the title. Before a scan is read each page is one placeholder, not a problem: the count is of
 * problems that exist (read, typed, or named by the file's own text layer), and the pages still to read are said
 * beside it. */
function titleMeta(worksheet: Worksheet, unread: readonly number[], confirmed: number): string {
  const counted = worksheet.problems.filter((item) => item.text.trim() || item.expectedChoices != null || !unread.includes(item.page));
  const uncountedPages = unread.filter((page) => !counted.some((item) => item.page === page)).length;
  return [counted.length ? `${confirmed} / ${counted.length} 확인` : "",
    uncountedPages ? `${uncountedPages}쪽 읽기 전` : ""].filter(Boolean).join(" · ");
}

/** Problems whose reading the server could not vouch for and the teacher has not confirmed yet. */
function FlaggedNotice({ flagged, locked, onOpenFirst }: {
  readonly flagged: readonly Problem[];
  readonly locked: boolean;
  readonly onOpenFirst: () => void;
}) {
  return <Notice title={`읽은 내용을 다시 봐야 할 문항이 ${flagged.length}개 있어요`}>
    <div className="notice-row"><span>{`${flagged.slice(0, 8).map(problemLabel).join(", ")}${flagged.length > 8 ? " 등" : ""}: 두 문항이 합쳐졌거나 꼬리말이 섞였을 수 있어요. 해설을 만들기 전에 원본과 비교해 주세요.`}</span>
      <Button variant="quiet" disabled={locked} onClick={onOpenFirst}>첫 문항 보기</Button></div>
  </Notice>;
}

export type ProblemsViewProps = Pick<ViewProps,
  "worksheet" | "selected" | "locked" | "busy" | "generating" | "grid" | "fileInput"
  | "onSelect" | "onGrid" | "onChange" | "onProblemChange" | "onMove" | "onUpload" | "onStage" | "onTranscribe">;

export function ProblemsView({ worksheet, selected, locked, busy, generating, grid, fileInput, onSelect, onGrid, onChange, onProblemChange, onMove, onUpload, onStage, onTranscribe }: ProblemsViewProps) {
  const remaining = worksheet.problems.filter((item) => !item.confirmed && item.text.trim());
  const [confirmAll, setConfirmAll] = useState(false);
  const [replaceSource, setReplaceSource] = useState(false);
  const [removing, setRemoving] = useState<Problem | null>(null);
  const confirmed = worksheet.problems.filter((item) => item.confirmed).length;
  const allConfirmed = worksheet.problems.length > 0 && confirmed === worksheet.problems.length;
  const pickSource = () => {
    if (worksheet.source && worksheet.problems.some((item) => item.solution || item.text.trim())) setReplaceSource(true);
    else fileInput.current?.click();
  };
  // Moving on replaces the whole review pane, so the keyboard lands on the next problem's heading; confirming the
  // rest at once removes the trigger, so it lands on the step's next action (QA E2).
  const detail = useRef<HTMLDivElement>(null);
  const footer = useRef<HTMLDivElement>(null);
  const focusHeadingFor = useRef<string | null>(null);
  const [focusFooter, setFocusFooter] = useState(false);
  useEffect(() => {
    if (!focusHeadingFor.current || focusHeadingFor.current !== selected?.id) return;
    focusHeadingFor.current = null;
    detail.current?.querySelector<HTMLElement>(".problem-review h2")?.focus();
  }, [selected?.id]);
  useEffect(() => {
    if (!focusFooter) return;
    setFocusFooter(false);
    footer.current?.querySelector<HTMLElement>("button")?.focus();
  }, [focusFooter]);
  const confirmNext = (problem: Problem) => {
    const problems = worksheet.problems.map((item) => item.id === problem.id ? { ...item, confirmed: true } : item);
    onChange({ ...worksheet, problems });
    const at = problems.findIndex((item) => item.id === problem.id);
    const next = [...problems.slice(at + 1), ...problems.slice(0, at)].find((item) => !item.confirmed);
    if (next) { focusHeadingFor.current = next.id; onSelect(next.id); }
  };
  // Pages of a scan wait for placeholders to be read; reading is then the thing to do for those pages. A text
  // upload, a printed page, or an empty problem the teacher added is not an unread scan (F21).
  const unread = unreadPages(worksheet);
  const canTranscribe = unread.length > 0;
  const flagged = worksheet.problems.filter((item) => !item.confirmed && item.readIssues.length > 0);
  const addProblem = () => {
    const next = { ...newProblem(worksheet.problems.length), number: nextProblemNumber(worksheet.problems) };
    onChange({ ...worksheet, problems: [...worksheet.problems, next] }); onSelect(next.id); onGrid(false);
  };
  const remove = (problem: Problem) => {
    const rest = worksheet.problems.filter((item) => item.id !== problem.id);
    onChange({ ...worksheet, problems: keepNumberRun(worksheet.problems, rest) }); onSelect(null);
  };
  const openProblem = (id: string) => { onSelect(id); onGrid(false); };
  const confirmRemaining = () => {
    setConfirmAll(false);
    setFocusFooter(true);
    const ids = new Set(remaining.map((item) => item.id));
    onChange({ ...worksheet, problems: worksheet.problems.map((item) => ids.has(item.id) ? { ...item, confirmed: true } : item) });
  };
  return <>
    <div className="page-title"><h2 tabIndex={-1}>문항 확인</h2>
      {worksheet.problems.length ? <span className="page-title-meta">{titleMeta(worksheet, unread, confirmed)}</span> : null}</div>
    <input ref={fileInput} hidden type="file" accept={UPLOAD_ACCEPT} onChange={(event) => {
      if (event.target.files?.[0]) onUpload(event.target.files[0]);
      event.target.value = "";
    }} />
    {worksheet.source ? <SourceRow source={worksheet.source} locked={locked} onReplace={pickSource} />
      : worksheet.problems.length ? null : <UploadWell title="문제지를 올려 주세요" hint="문항을 나눠 하나씩 확인할 수 있게 준비해요."
        busy={busy === UPLOAD_LABEL} disabled={locked} onFile={onUpload} onManual={addProblem} onSample={() => onUpload(sampleFile())} />}
    {canTranscribe && !generating ? <TranscribeAction worksheet={worksheet} unread={unread} locked={locked} onTranscribe={onTranscribe} /> : null}
    {worksheet.source && !worksheet.problems.length && !canTranscribe ? <div className="view-toolbar">
      <p className="muted">문항이 없어요. 직접 추가하거나 다른 파일로 바꿔 주세요.</p>
      <Button variant="quiet" disabled={locked} onClick={addProblem}><Plus size={20} strokeWidth={1.75} aria-hidden />문항 추가</Button>
    </div> : null}
    {worksheet.problems.length ? <>
      <div className="view-toolbar">
        <Segmented label="문항 보기" value={grid ? "grid" : "focus"} disabled={locked}
          options={[{ value: "grid", label: "전체" }, { value: "focus", label: "하나씩" }]}
          onChange={(value) => onGrid(value === "grid")} />
        <div className="cluster">
          <Button variant="quiet" disabled={locked} onClick={addProblem}><Plus size={20} strokeWidth={1.75} aria-hidden />문항 추가</Button>
          {remaining.length > 1 ? <Button disabled={locked} onClick={() => setConfirmAll(true)}>남은 {remaining.length}문항 모두 확인</Button> : null}
        </div>
      </div>
      {flagged.length ? <FlaggedNotice flagged={flagged} locked={locked} onOpenFirst={() => openProblem(flagged[0].id)} /> : null}
      {grid ? <ProblemGrid worksheet={worksheet} unread={unread} onOpen={openProblem} />
        : selected ? <div className="list-detail problem-detail" ref={detail}>
          <ProblemRail worksheet={worksheet} selectedId={selected.id} unread={unread} onSelect={onSelect} />
          <ProblemReview key={selected.id} problem={selected} worksheet={worksheet} disabled={locked} onChange={onProblemChange} onMove={onMove}
            onConfirmNext={() => confirmNext(selected)}
            onRemove={() => { if (selected.text.trim() || selected.solution) setRemoving(selected); else remove(selected); }} />
        </div> : null}
    </> : null}
    {worksheet.problems.length ? <div className="stage-footer" ref={footer}>
      <Button variant={allConfirmed ? "primary" : "secondary"} onClick={() => onStage("frame")}>해설지 양식 선택</Button></div> : null}
    <AlertDialog open={confirmAll} title="남은 문항을 모두 확인할까요?"
      description={`${remaining.length}문항을 확인 완료로 표시해요. 전체 보기에서 원문과 읽은 내용을 먼저 비교해 주세요.${flagged.length ? ` 읽기 점검에 걸린 ${flagged.length}문항(${flagged.slice(0, 5).map(problemLabel).join(", ")}${flagged.length > 5 ? " 등" : ""})도 함께 확인으로 표시돼요.` : ""}`}
      confirmLabel="모두 확인으로 표시" onCancel={() => setConfirmAll(false)}
      onConfirm={confirmRemaining} />
    <AlertDialog open={removing !== null} tone="danger" title={`${removing ? problemLabel(removing) : ""} 문항을 삭제할까요?`}
      description={removing?.solution ? "문항과 그 해설이 해설지에서 빠져요." : "문항이 해설지에서 빠져요."}
      confirmLabel="문항 삭제" onCancel={() => setRemoving(null)}
      onConfirm={() => { if (removing) remove(removing); setRemoving(null); }} />
    <AlertDialog open={replaceSource} tone="danger" title="문제지를 바꿀까요?"
      description="지금 만든 문항과 해설이 새 파일의 내용으로 바뀌어요. 필요한 해설은 먼저 내보내 주세요."
      confirmLabel="파일 바꾸기" onCancel={() => setReplaceSource(false)}
      onConfirm={() => { setReplaceSource(false); fileInput.current?.click(); }} />
  </>;
}
