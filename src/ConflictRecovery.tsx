import { useCallback, useEffect, useId, useRef } from "react";
import type { Worksheet } from "./client";
import { versionName } from "./VersionHistory";
import { audienceLabel, frameLabel } from "./catalog";
import { problemLabel } from "./worksheet-rules";
import { diffWorksheets } from "./version-diff";
import type { BlockDiff, Change, ProblemDiff, SolutionDiff } from "./version-diff";
import { Badge } from "./controls";
import { RichText } from "./DocBlocks";
import { Button, Notice } from "./ui";

export type WorksheetConflict = {
  readonly local: Worksheet;
  readonly latest: Worksheet | null;
};

const KIND = {
  added: { word: "추가됨", tone: "info" },
  removed: { word: "지워짐", tone: "danger" },
  changed: { word: "바뀜", tone: "neutral" },
} as const;

const FIELD = { heading: "단계 제목", body: "설명", latex: "수식" } as const;

/** One changed value, read left to right: the latest save, then the teacher's edit, each side named. */
function ChangeText({ change }: { readonly change: Change<string> }) {
  return <span className="conflict-change">
    <span className="conflict-side">
      <span className="conflict-tag">최신 저장본</span>
      {change.before ? <span className="conflict-before"><RichText text={change.before} /></span>
        : <span className="conflict-none">(없음)</span>}
    </span>
    <span className="conflict-arrow" aria-hidden>→</span>
    <span className="conflict-side">
      <span className="conflict-tag">내 편집본</span>
      {change.after ? <span className="conflict-after"><RichText text={change.after} /></span>
        : <span className="conflict-none">(없음)</span>}
    </span>
  </span>;
}

function BlockRow({ block }: { readonly block: BlockDiff }) {
  const kind = KIND[block.kind];
  return <li>
    <span><RichText text={block.label} /></span> <Badge tone={kind.tone}>{kind.word}</Badge>
    {block.fields.length ? <ul className="conflict-detail">
      {block.fields.map((field) => <li key={field.field}>
        <span>{FIELD[field.field]}</span> <ChangeText change={field} />
      </li>)}
    </ul> : null}
  </li>;
}

function SolutionRow({ solution }: { readonly solution: SolutionDiff }) {
  const kind = KIND[solution.kind];
  return <li>
    <span>해설</span> <Badge tone={kind.tone}>{kind.word}</Badge>
    {solution.kind === "changed" ? <ul className="conflict-detail">
      {solution.status ? <li>검토 상태 바뀜</li> : null}
      {solution.title ? <li><span>해설 제목</span> <ChangeText change={solution.title} /></li> : null}
      {solution.finalAnswer ? <li><span>정답</span> <ChangeText change={solution.finalAnswer} /></li> : null}
      {solution.blocks.map((block) => <BlockRow key={block.id} block={block} />)}
    </ul> : null}
  </li>;
}

function ProblemRow({ problem }: { readonly problem: ProblemDiff }) {
  const kind = KIND[problem.kind];
  return <li className="conflict-item">
    <span className="conflict-item-head"><strong>{problemLabel(problem)}</strong> <Badge tone={kind.tone}>{kind.word}</Badge></span>
    {problem.kind === "changed" ? <ul className="conflict-detail">
      {problem.text ? <li><span>문제 글</span> <ChangeText change={problem.text} /></li> : null}
      {problem.memo ? <li><span>풀이 메모</span> <ChangeText change={problem.memo} /></li> : null}
      {problem.solution ? <SolutionRow solution={problem.solution} /> : null}
    </ul> : null}
  </li>;
}

/** What differs between the latest save and the teacher's edit; when nothing does, only the revision moved. */
function ConflictDiff({ diff }: { readonly diff: ReturnType<typeof diffWorksheets> }) {
  const changed = diff.title !== null || diff.frame !== null || diff.audience !== null || diff.problems.length > 0;
  return changed ? <ul className="conflict-diff">
    {diff.title ? <li className="conflict-item">
      <span className="conflict-item-head"><strong>제목</strong> <Badge tone={KIND.changed.tone}>{KIND.changed.word}</Badge></span>
      <ChangeText change={diff.title} />
    </li> : null}
    {diff.frame ? <li className="conflict-item">
      <span className="conflict-item-head"><strong>양식</strong> <Badge tone={KIND.changed.tone}>{KIND.changed.word}</Badge></span>
      <ChangeText change={{ before: frameLabel(diff.frame.before), after: frameLabel(diff.frame.after) }} />
    </li> : null}
    {diff.audience ? <li className="conflict-item">
      <span className="conflict-item-head"><strong>대상</strong> <Badge tone={KIND.changed.tone}>{KIND.changed.word}</Badge></span>
      <ChangeText change={{ before: audienceLabel(diff.audience.before), after: audienceLabel(diff.audience.after) }} />
    </li> : null}
    {diff.problems.map((problem) => <ProblemRow key={problem.id} problem={problem} />)}
  </ul> : <p className="conflict-same">내용은 같고 판본 번호만 달라요.</p>;
}

/** The comparison is expanded, not collapsed (6.9): differences only, read from the newest save to this edit. */
export function ConflictRecovery({ conflict, busy, error, onCompare, onResolve, onDismiss, onDismissError }: {
  readonly conflict: WorksheetConflict;
  readonly busy: boolean;
  /** A failed request made from the dialog (the comparison); shown here, where the keyboard is. */
  readonly error?: string | null;
  readonly onCompare: () => void;
  readonly onResolve: (useLocal: boolean) => void;
  /** Closes the dialog with the teacher's edits still on screen, unsaved; the next save asks again. */
  readonly onDismiss: () => void;
  readonly onDismissError?: () => void;
}) {
  const id = useId();
  const attach = useCallback((node: HTMLDialogElement | null) => {
    if (!node || node.open) return;
    if (typeof node.showModal === "function") node.showModal();
    else node.setAttribute("open", "");
  }, []);
  const diff = conflict.latest ? diffWorksheets(conflict.latest, conflict.local) : null;
  // 최신 저장본과 비교 is replaced by the comparison it asked for; the keyboard moves there, inside the dialog,
  // instead of falling out of it to the page body (R12, UC-I06).
  const comparison = useRef<HTMLElement>(null);
  const compared = conflict.latest !== null;
  useEffect(() => { if (compared) comparison.current?.focus({ preventScroll: true }); }, [compared]);
  // The dialog is never a dead end: when the comparison cannot be fetched, the teacher keeps the edits on screen and
  // decides later; nothing is saved by closing.
  const later = <Button variant="quiet" disabled={busy} onClick={onDismiss}>나중에 정할게요 (내 편집본 유지)</Button>;
  // biome-ignore lint/a11y/noRedundantRoles: R11 asks the overlay to expose an explicit dialog role; <dialog> implies it.
  return <dialog ref={attach} className="conflict-dialog" role="dialog" aria-modal="true" aria-labelledby={id}
    onCancel={(event) => event.preventDefault()}>
    <section className="conflict-recovery">
      <h2 id={id}>다른 창에서 저장한 내용이 있어요</h2>
      <p>최신 저장본과 비교하고 어느 내용으로 작업할지 골라 주세요. 자동으로 덮어쓰지 않아요.</p>
      {error ? <Notice kind="error" tabIndex={-1}><span>{error}</span>
        {onDismissError ? <Button variant="quiet" onClick={onDismissError}>닫기</Button> : null}</Notice> : null}
      {!conflict.latest || !diff ? <>
        <Button disabled={busy} onClick={onCompare}>최신 저장본과 비교</Button>
        <div className="cluster conflict-later">{later}</div>
      </> : <>
        <section className="conflict-comparison" ref={comparison} tabIndex={-1} aria-label="최신 저장본과 내 편집본 비교">
          <p className="conflict-versions">
            <span className="conflict-version"><span className="conflict-version-label">최신 저장본</span><Badge>{versionName(conflict.latest.revision)}</Badge></span>
            <span className="conflict-version"><span className="conflict-version-label">내 편집본</span><Badge>{versionName(conflict.local.revision)}</Badge></span>
          </p>
          <ConflictDiff diff={diff} />
        </section>
        <Notice title="내 편집본을 고르면">
          최신 저장본의 제목·양식·대상·문항을 이 편집본으로 바꿔요. 아직 저장하지 않아요. 확인한 뒤 직접 저장해 주세요.
        </Notice>
        {/* One action row, in the order it is read and tabbed: the way out at the start, the two choices at the end. */}
        <div className="cluster conflict-actions">
          <span className="conflict-later">{later}</span>
          <Button disabled={busy} onClick={() => onResolve(false)}>최신 저장본 사용</Button>
          <Button variant="primary" disabled={busy} onClick={() => onResolve(true)}>내 편집본으로 계속</Button>
        </div>
      </>}
    </section>
  </dialog>;
}
