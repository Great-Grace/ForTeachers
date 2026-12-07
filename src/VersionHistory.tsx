import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { ArrowLeft, Check, X } from "lucide-react";
import { ApiError, audienceLabel, frameLabel, getWorksheetVersion, getWorksheetVersions, problemLabel } from "./client";
import type { VersionSummary, Worksheet } from "./client";
import { diffWorksheets } from "./version-diff";
import type { ProblemDiff } from "./version-diff";
import { timeLabel } from "./time";
import { AlertDialog, Badge, StatusBadge } from "./controls";
import { Button, IconButton, Notice } from "./ui";
import { RichText } from "./DocBlocks";
import "./styles/version-history.css";

const KIND_NAMES: Record<"added" | "removed" | "changed", string> = { added: "추가됨", removed: "삭제됨", changed: "바뀜" };
const FIELD_LABELS: Record<string, string> = { heading: "단계 제목", body: "내용", latex: "수식" };
const STATUS_WORDS: Record<string, string> = { draft: "검토할 초안", approved: "승인됨" };
/** A saved revision is "N판" everywhere (the drawer, the conflict view, 내 해설 스타일); 판 ends in ㄴ, so the particles
    are always 으로 and 과. */
export const versionName = (revision: number) => `${revision}판`;

function statusBadge(value: string) {
  if (value === "approved") return <StatusBadge status="approved" />;
  if (value === "draft") return <StatusBadge status="draft" />;
  return value ? <Badge>{STATUS_WORDS[value] ?? value}</Badge> : <span className="diff-none">(없음)</span>;
}

/** Two columns, older on `--info-wash`, newer on `--success-wash`, both with a word label (5.15). */
function CompareBox({ label, beforeLabel, before, afterLabel, after, beforeNode, afterNode }: {
  readonly label?: string;
  readonly beforeLabel: string;
  readonly before: string;
  readonly afterLabel: string;
  readonly after: string;
  readonly beforeNode?: ReactNode;
  readonly afterNode?: ReactNode;
}) {
  return <div className="diff-field">
    {label ? <span className="diff-field-label">{label}</span> : null}
    <div className="diff-columns">
      <div className="diff-cell older">
        <span className="diff-cell-label">{beforeLabel}</span>
        <div className="diff-cell-body">{beforeNode ?? (before ? <RichText text={before} /> : <span className="diff-none">(없음)</span>)}</div>
      </div>
      <div className="diff-cell newer">
        <span className="diff-cell-label">{afterLabel}</span>
        <div className="diff-cell-body">{afterNode ?? (after ? <RichText text={after} /> : <span className="diff-none">(없음)</span>)}</div>
      </div>
    </div>
  </div>;
}

function ProblemDiffView({ problem, selectedRev }: {
  readonly problem: ProblemDiff;
  readonly selectedRev: number;
}) {
  const before = versionName(selectedRev);
  const after = "지금";
  return <article className="diff-card">
    <header className="diff-card-head"><span>{problemLabel(problem)}</span><Badge>{KIND_NAMES[problem.kind]}</Badge></header>
    {problem.text ? <CompareBox label="문제 원문" beforeLabel={before} before={problem.text.before} afterLabel={after} after={problem.text.after} /> : null}
    {problem.memo ? <CompareBox label="풀이 메모" beforeLabel={before} before={problem.memo.before} afterLabel={after} after={problem.memo.after} /> : null}
    {problem.solution ? <>
      {problem.solution.status ? <CompareBox label="해설 검토 상태" beforeLabel={before} before={problem.solution.status.before}
        afterLabel={after} after={problem.solution.status.after}
        beforeNode={statusBadge(problem.solution.status.before)} afterNode={statusBadge(problem.solution.status.after)} /> : null}
      {problem.solution.title ? <CompareBox label="해설 제목" beforeLabel={before} before={problem.solution.title.before}
        afterLabel={after} after={problem.solution.title.after} /> : null}
      {problem.solution.finalAnswer ? <CompareBox label="정답" beforeLabel={before} before={problem.solution.finalAnswer.before}
        afterLabel={after} after={problem.solution.finalAnswer.after} /> : null}
      {problem.solution.blocks.map((block) => <div className="diff-block" key={block.id}>
        <h4><span className="diff-block-label"><RichText text={block.label} /></span> <span className="diff-kind">{KIND_NAMES[block.kind]}</span></h4>
        {block.fields.map((field) => <CompareBox key={field.field} label={FIELD_LABELS[field.field] ?? field.field}
          beforeLabel={before} before={field.before} afterLabel={after} after={field.after} />)}
      </div>)}
    </> : null}
  </article>;
}

export function VersionHistory({ worksheet, disabled, dirty, onRestore, onClose }: {
  readonly worksheet: Worksheet;
  readonly disabled: boolean;
  readonly dirty: boolean;
  readonly onRestore: (fromRevision: number) => void;
  readonly onClose: () => void;
}) {
  const [versions, setVersions] = useState<VersionSummary[]>([]);
  const [selectedRevision, setSelectedRevision] = useState<number | null>(null);
  const [selectedWorksheet, setSelectedWorksheet] = useState<Worksheet | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [confirmRestore, setConfirmRestore] = useState(false);
  const [detailOpen, setDetailOpen] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const rowRefs = useRef(new Map<number, HTMLButtonElement>());

  useEffect(() => {
    const node = dialog.current;
    if (!node || node.open) return;
    // The 판본 기록 button that opened the drawer gets the keyboard back when the drawer goes, however it closed.
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    if (typeof node.showModal === "function") node.showModal();
    else node.setAttribute("open", "");
    node.querySelector<HTMLButtonElement>(".drawer-close")?.focus();
    return () => { if (opener?.isConnected) opener.focus(); };
  }, []);

  useEffect(() => {
    if (detailOpen) {
      dialog.current?.querySelector<HTMLButtonElement>(".compare-back")?.focus();
      return;
    }
    if (selectedRevision === null) return;
    const row = rowRefs.current.get(selectedRevision);
    row?.focus();
    row?.scrollIntoView({ block: "nearest" });
  }, [detailOpen, selectedRevision]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    getWorksheetVersions(worksheet.id).then((items) => {
      if (active) { setVersions(items); setError(null); }
    }).catch((err: unknown) => {
      if (active) setError(err instanceof ApiError || err instanceof Error ? err.message : "판본 목록을 읽지 못했어요.");
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [worksheet.id]);

  const select = async (revision: number) => {
    if (revision === worksheet.revision) return;
    setSelectedRevision(revision);
    setDetailOpen(true);
    setLoading(true); setError(null);
    try {
      setSelectedWorksheet(await getWorksheetVersion(worksheet.id, revision));
    } catch (err: unknown) {
      setError(err instanceof ApiError || err instanceof Error ? err.message : "판본 내용을 읽지 못했어요.");
    } finally { setLoading(false); }
  };

  const diff = selectedWorksheet ? diffWorksheets(selectedWorksheet, worksheet) : null;
  const hasDiff = diff && (diff.title !== null || diff.frame !== null || diff.audience !== null || diff.problems.length > 0);
  const before = selectedRevision === null ? "" : versionName(selectedRevision);
  const after = "지금";

  // Escape with no user activation behind it closes the native dialog regardless of preventDefault (Chrome close
  // watcher); the close event then keeps the screen in step so the drawer does not linger closed but mounted.
  return <dialog ref={dialog} className="version-drawer" aria-label="판본 기록"
    onCancel={(event) => { event.preventDefault(); onClose(); }} onClose={onClose}>
    <header className="drawer-head">
      <h2>판본 기록</h2>
      <IconButton className="drawer-close" label="판본 기록 닫기" onClick={onClose}><X size={20} strokeWidth={1.75} aria-hidden /></IconButton>
    </header>
    <div className="drawer-body">
      {error ? <Notice kind="error" title="판본을 읽지 못했어요">{error}</Notice> : null}
      {detailOpen && selectedRevision !== null ? <section className="version-compare" aria-label="판본 비교">
        <div className="compare-head">
          <div className="compare-title">
            <IconButton className="compare-back" label="판본 목록으로" onClick={() => setDetailOpen(false)}>
              <ArrowLeft size={20} strokeWidth={1.75} aria-hidden />
            </IconButton>
            <strong>{`${before}과 지금`}</strong>
          </div>
          <Button variant="primary" disabled={disabled || dirty || loading} onClick={() => setConfirmRestore(true)}>이 판본으로 되돌리기</Button>
        </div>
        {dirty ? <Notice title="먼저 저장해 주세요">저장하지 않은 수정이 있어 되돌릴 수 없어요.</Notice> : null}
        {loading ? <div className="version-skeleton" role="status" aria-label="판본을 비교하는 중">
          <span className="boot-block" aria-hidden="true" /><span className="boot-block" aria-hidden="true" /></div> : null}
        {!loading && !hasDiff ? <p className="drawer-empty">지금 저장본과 같아요.</p> : null}
        {!loading && hasDiff ? <div className="diff-content">
          {diff?.title ? <article className="diff-card"><header className="diff-card-head"><span>해설지 제목</span><Badge>바뀜</Badge></header>
            <CompareBox beforeLabel={before} before={diff.title.before} afterLabel={after} after={diff.title.after} /></article> : null}
          {diff?.frame ? <article className="diff-card"><header className="diff-card-head"><span>해설지 양식</span><Badge>바뀜</Badge></header>
            <CompareBox beforeLabel={before} before={frameLabel(diff.frame.before)} afterLabel={after} after={frameLabel(diff.frame.after)} /></article> : null}
          {diff?.audience ? <article className="diff-card"><header className="diff-card-head"><span>해설 대상</span><Badge>바뀜</Badge></header>
            <CompareBox beforeLabel={before} before={audienceLabel(diff.audience.before)} afterLabel={after} after={audienceLabel(diff.audience.after)} /></article> : null}
          {diff?.problems.map((problem) => <ProblemDiffView key={problem.id} problem={problem} selectedRev={selectedRevision} />)}
        </div> : null}
      </section> : <section className="version-list" aria-label="저장된 판본 목록">
        {loading && !versions.length ? <div className="version-skeleton" role="status" aria-label="판본 목록을 읽는 중">
          <span className="boot-block" aria-hidden="true" /><span className="boot-block" aria-hidden="true" />
        </div> : null}
        {!loading && !versions.length ? <p className="drawer-empty">저장한 판본이 아직 없어요.</p> : null}
        {versions.map((version) => {
          const isCurrent = version.revision === worksheet.revision;
          const isSelected = version.revision === selectedRevision;
          return <button type="button" key={version.revision} disabled={disabled || isCurrent}
            ref={(node) => { if (node) rowRefs.current.set(version.revision, node); else rowRefs.current.delete(version.revision); }}
            className={`version-row ${isCurrent ? "current" : ""} ${isSelected ? "selected" : ""}`}
            aria-current={isSelected ? "true" : undefined}
            onClick={() => void select(version.revision)}>
            <span className="version-row-head">
              {isSelected ? <Check size={16} strokeWidth={2.25} aria-hidden className="rail-check" /> : null}
              <strong>{versionName(version.revision)}</strong>
              {isCurrent ? <StatusBadge status="current" /> : null}
            </span>
            <span className="version-row-meta"><span>{timeLabel(version.updatedAt)}</span><span>{`승인 ${version.approvedCount}/${version.problemCount}`}</span></span>
          </button>;
        })}
      </section>}
    </div>
    <AlertDialog open={confirmRestore}
      title={selectedRevision === null ? "이 판본으로 되돌릴까요?" : `${versionName(selectedRevision)}으로 되돌릴까요?`}
      description="지금 내용은 판본 기록에 남아요. 고른 내용은 새 판본으로 바로 저장돼요."
      confirmLabel="이 판본으로 되돌리기" onCancel={() => setConfirmRestore(false)}
      onConfirm={() => {
        setConfirmRestore(false);
        if (selectedRevision !== null) onRestore(selectedRevision);
      }} />
  </dialog>;
}
