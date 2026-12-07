import { useEffect, useRef, useState } from "react";
import { ArrowDown, ArrowUp, Check, CircleCheck, ExternalLink } from "lucide-react";
import { depths } from "./catalog";
import { changeProblem, emptyChoices, problemLabel } from "./worksheet-rules";
import type { Problem, Worksheet } from "./client";
import { AlertDialog, StatusBadge } from "./controls";
import { Button, IconButton, Notice } from "./ui";
import { FigureStrip, RichText } from "./DocBlocks";
import { FigurePlacements, TableEditor } from "./ProblemLayout";
import { unreadPages } from "./worksheet-stage";
import { FigureSection } from "./FigureSection";
import { SourcePage } from "./SourcePage";

/** What to do with a problem whose text is empty but that is not a page waiting for a scan to be read. */
export const EMPTY_PROBLEM = "내용을 채우거나 문항을 삭제해 주세요.";
/** The edit field of a recognised problem: the teacher reads the rendered text above it and meets the `$…$` source
 * only here, where a wrong reading is fixed. */
export const FIX_LABEL = "틀린 곳은 여기서 고쳐요";

export function ProblemReview({ problem, worksheet, disabled, onChange, onMove, onRemove, onConfirmNext }: {
  readonly problem: Problem;
  readonly worksheet: Worksheet;
  readonly disabled: boolean;
  readonly onChange: (problem: Problem) => void;
  readonly onMove: (direction: -1 | 1) => void;
  readonly onRemove: () => void;
  /** Confirms this problem and moves to the next one still to confirm. */
  readonly onConfirmNext: () => void;
}) {
  // A text upload is already the recognition, so only pictures and PDFs get the side-by-side source pane.
  const image = worksheet.source && worksheet.source.kind !== "text";
  const others = worksheet.problems.filter((item) => item.id !== problem.id && !item.confirmed && item.text.trim()).length;
  const sourceLink = worksheet.source ? <a className={`button ${image ? "quiet" : "secondary"} source-link`} href={worksheet.source.url} target="_blank" rel="noreferrer">
    <ExternalLink size={20} strokeWidth={1.75} aria-hidden />원본 파일 열기</a> : null;
  // Changing the problem's text, memo, depth, figure facts or tables throws its explanation away (changeProblem).
  // With an explanation on the sheet those fields wait behind one explicit choice instead of vanishing on a keystroke.
  const [unlocked, setUnlocked] = useState(false);
  const [askUnlock, setAskUnlock] = useState(false);
  const frozen = Boolean(problem.solution) && !unlocked;
  const inputDisabled = disabled || frozen;
  // 확인 완료 on the last problem swaps the button for the confirmed row, so focus moves onto that row (QA E2).
  const confirmedBar = useRef<HTMLDivElement>(null);
  const [focusBar, setFocusBar] = useState(false);
  useEffect(() => {
    if (!focusBar) return;
    setFocusBar(false);
    if (problem.confirmed) confirmedBar.current?.querySelector<HTMLElement>("button")?.focus();
  }, [focusBar, problem.confirmed]);
  return <section className="problem-review">
    <div className="section-head"><div><h2 tabIndex={-1}>{problemLabel(problem)} 문제</h2>
      {problem.confirmed ? <StatusBadge status="confirmed" /> : <StatusBadge status="unconfirmed" />}</div>
      <div className="cluster">
        {image ? null : sourceLink}
        <IconButton label="순서 위로" disabled={disabled} onClick={() => onMove(-1)}><ArrowUp size={20} strokeWidth={1.75} aria-hidden /></IconButton>
        <IconButton label="순서 아래로" disabled={disabled} onClick={() => onMove(1)}><ArrowDown size={20} strokeWidth={1.75} aria-hidden /></IconButton>
        <Button variant="quiet" className="danger" disabled={disabled} onClick={onRemove}>문항 삭제</Button>
      </div></div>
    <div className={`source-editor${image ? "" : " text-only"}`}>
      {image ? <section className="source-pane"><div className="source-heading"><strong>문제지 원본</strong><span>{problem.page}쪽</span></div>
        <SourcePage key={problem.id} worksheet={worksheet} problem={problem} />
        {sourceLink}
      </section> : null}
      <section className="recognition-pane">
        {!problem.text.trim() && !unreadPages(worksheet).includes(problem.page) ? <Notice title="문항 내용이 비어 있어요">
          <div className="notice-row"><span>{EMPTY_PROBLEM}</span></div>
        </Notice> : null}
        {problem.readIssues.length && !problem.confirmed ? <Notice title="읽은 내용을 원본과 비교해 주세요">
          <ul className="read-issues">{problem.readIssues.map((issue) => <li key={issue}>{issue}</li>)}</ul>
        </Notice> : null}
        {frozen ? <Notice title={problem.solution?.status === "approved" ? "승인한 해설이 있는 문항이에요" : "해설이 있는 문항이에요"}>
          <div className="notice-row"><span>문제 글·메모·깊이·그림 조건·표를 고치면 지금 해설이 지워지고 새로 만들어야 해요.</span>
            <Button variant="quiet" disabled={disabled} onClick={() => setAskUnlock(true)}>문항 고치기</Button></div>
        </Notice> : null}
        <div className="number-fields">
          <label className="field narrow">문항 번호<input value={problem.number} disabled={disabled}
            onChange={(event) => onChange({ ...problem, number: event.target.value })} /></label>
          {(worksheet.source?.pageCount ?? 1) > 1 ? <label className="field narrow">원문 쪽<input type="number" min={1} max={worksheet.source?.pageCount ?? 1} value={problem.page} disabled={disabled}
            onChange={(event) => {
              const page = event.target.valueAsNumber;
              if (Number.isInteger(page) && page >= 1 && page <= (worksheet.source?.pageCount ?? 1)) onChange({ ...problem, page, confirmed: false });
            }} /></label> : null}
        </div>
        {image ? <div className="problem-preview recognized-text"><span className="field-hint">인식한 문제</span>
          {problem.text.trim() ? <RichText text={problem.text} /> : <span className="muted">아직 읽은 내용이 없어요.</span>}</div> : null}
        <label className="field">{image ? FIX_LABEL : "문제"}<textarea rows={6} value={problem.text} disabled={inputDisabled} placeholder="예: $2x+3=11$의 해를 구하시오."
          aria-describedby={emptyChoices(problem.text).length ? `empty-choices-${problem.id}` : undefined}
          onChange={(event) => onChange(changeProblem(problem, { text: event.target.value, confirmed: false }))} /></label>
        {emptyChoices(problem.text).length ? <p className="field-hint choice-gap" id={`empty-choices-${problem.id}`} role="status">
          {`${emptyChoices(problem.text).join("·")} 선지가 비어 있어요. 채우거나 지워 주세요.`}</p> : null}
        {!image && problem.text.includes("$") ? <div className="problem-preview"><span className="field-hint">미리보기</span>
          <RichText text={problem.text} /></div> : null}
        {problem.assets?.length ? <section className="problem-figures" aria-label="문제의 그림">
          <FigureStrip worksheetId={worksheet.id} problem={problem} />
          <FigurePlacements problem={problem} disabled={disabled} onChange={onChange} />
        </section> : null}
        {problem.needsFigure || problem.figureFacts.length > 0 || problem.graphChoice
          ? <FigureSection problem={problem} disabled={inputDisabled} confirmDisabled={disabled} onChange={onChange} /> : null}
        <TableEditor problem={problem} disabled={inputDisabled} onChange={onChange} />
        <section className="memo-block"><h3>풀이 방향</h3>
          <label className="field">꼭 넣었으면 하는 설명<textarea value={problem.memo} disabled={inputDisabled} rows={3}
            placeholder="예: 공식을 쓰는 이유부터 설명하고, 부등호 방향을 짚어 주세요…"
            onChange={(event) => onChange(changeProblem(problem, { memo: event.target.value }))} /></label>
          <label className="field">해설 깊이<select value={problem.depth} disabled={inputDisabled}
            onChange={(event) => onChange(changeProblem(problem, { depth: event.target.value as Problem["depth"] }))}>
            {depths.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}</select>
            <span className="field-hint">자동이면 문제와 풀이를 보고 짧게·보통·깊게 중에서 정해요.</span></label>
        </section>
        {problem.confirmed ? <div className="confirm-bar confirmed" ref={confirmedBar}>
          <p className="confirmed-line"><CircleCheck size={20} strokeWidth={1.75} aria-hidden />원문과 비교해 확인했어요.</p>
          <div className="cluster">
            {others > 0 ? <Button disabled={disabled} onClick={onConfirmNext}>다음 문항</Button> : null}
            <Button variant="quiet" disabled={disabled} onClick={() => onChange({ ...problem, confirmed: false })}>확인 취소</Button>
          </div>
        </div> : <div className="confirm-bar">
          <p className="field-hint">원문과 비교해 번호·조건·수식·보기가 맞으면 확인해 주세요. 틀린 곳은 위에서 바로 고칠 수 있어요.</p>
          <Button variant="primary" disabled={disabled || !problem.text.trim()} onClick={() => { setFocusBar(true); onConfirmNext(); }}>
            <Check size={20} strokeWidth={1.75} aria-hidden />{others > 0 ? "확인하고 다음 문항으로" : "확인 완료"}</Button>
        </div>}
      </section>
    </div>
    <AlertDialog open={askUnlock} tone="danger" title="해설을 지우고 문항을 고칠까요?"
      description="고치기 시작하면 이 문항의 지금 해설이 지워져요. 고친 뒤 해설을 다시 만들어 주세요."
      confirmLabel="해설 지우고 고치기" onCancel={() => setAskUnlock(false)}
      onConfirm={() => { setAskUnlock(false); setUnlocked(true); }} />
  </section>;
}
