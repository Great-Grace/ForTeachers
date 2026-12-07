import { problemLabel } from "./worksheet-rules";
import type { Problem, Worksheet } from "./client";
import { railPreview } from "./doc-blocks";
import { StatusBadge } from "./controls";
import { RichText } from "./DocBlocks";
import { EMPTY_PROBLEM } from "./ProblemReview";

/** What stands in for the text of a problem that has none: its page is still to be read, or it is the teacher's to fill. */
function emptyText(unread: readonly number[], problem: Problem): string {
  return unread.includes(problem.page) ? "아직 읽은 내용이 없어요" : EMPTY_PROBLEM;
}

function TileBadges({ item }: { readonly item: Problem }) {
  return <span className="problem-tile-badges">
    {item.needsFigure ? <StatusBadge status={item.figureFactsConfirmed ? "figureConfirmed" : "figure"} />
      : item.assets?.length ? <StatusBadge status="figureAttached" /> : null}
    {item.readIssues.length && !item.confirmed ? <StatusBadge status="readIssue" /> : null}
    <StatusBadge status={item.confirmed ? "confirmed" : "unconfirmed"} />
  </span>;
}

/** 전체: every problem as a tile; a tile opens its problem. */
export function ProblemGrid({ worksheet, unread, onOpen }: {
  readonly worksheet: Worksheet;
  readonly unread: readonly number[];
  readonly onOpen: (id: string) => void;
}) {
  const paged = (worksheet.source?.pageCount ?? 1) > 1;
  return <div className="problem-grid">{worksheet.problems.map((item) => <button type="button" key={item.id} className="problem-tile"
    onClick={() => onOpen(item.id)}>
    <span className="problem-tile-head"><span className="problem-number">{problemLabel(item)}</span>
      <TileBadges item={item} /></span>
    {item.text ? <p><RichText text={item.text} /></p> : <p className="problem-tile-empty">{emptyText(unread, item)}</p>}
    {item.memo || paged ? <span className="problem-tile-foot">
      {[paged ? `${item.page}쪽` : "", item.memo ? "풀이 메모 있음" : ""].filter(Boolean).join(", ")}</span> : null}
  </button>)}</div>;
}

/** What a screen reader hears for a problem in the rail: its number, then what it carries and where it stands. */
function railLabel(item: Problem): string {
  return `${problemLabel(item)} 문항, ${item.needsFigure || item.assets?.length ? "그림 있음, " : ""}${item.readIssues.length && !item.confirmed ? "읽기 점검 필요, " : ""}${item.confirmed ? "확인 완료" : "확인 필요"}`;
}

/** 하나씩: the problems down the side of the one being reviewed. */
export function ProblemRail({ worksheet, selectedId, unread, onSelect }: {
  readonly worksheet: Worksheet;
  readonly selectedId: string;
  readonly unread: readonly number[];
  readonly onSelect: (id: string) => void;
}) {
  return <nav className="problem-rail" aria-label="문항 목록">{worksheet.problems.map((item) =>
    <button type="button" key={item.id} className={`problem-item ${selectedId === item.id ? "selected" : ""}`}
      aria-current={selectedId === item.id ? "true" : undefined}
      aria-label={railLabel(item)}
      onClick={() => onSelect(item.id)}>
      <span className="problem-item-heading"><span>{problemLabel(item)}</span></span>
      <StatusBadge status={item.confirmed ? "confirmed" : "unconfirmed"} />
      <span className="problem-item-text">{item.text.trim() ? <RichText text={railPreview(item.text)} /> : emptyText(unread, item)}</span>
    </button>)}</nav>;
}
