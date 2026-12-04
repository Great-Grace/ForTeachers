import { Button } from "./ui";
import { MissedBadge } from "./controls";
import type { MissedCause, Solution } from "./harness-contracts";

/** A teacher-written explanation starts from one empty step; the server marks it as unverified. */
export function blankSolution(): Solution {
  return {
    title: "", summary: "", steps: [{ heading: "풀이", body: "", latex: null }], finalAnswer: "", checks: [],
    status: "draft", model: null, contractStatus: "legacy_unverified", acknowledgedChecks: [], document: [],
  };
}

/** Why the last generation left a problem without a draft: its kind and the server's reason with the next step. */
export type Missed = { readonly cause: MissedCause; readonly message: string };

/* The kind's own sentence (server/reasons.py CAUSES), for jobs stored before each failure carried its message. */
const MISSED_REASONS: Readonly<Record<MissedCause, string>> = {
  figure: "그림 조건이 없어 해설을 만들 수 없었어요. 문항 확인에서 그림 조건을 적고 확인하거나 '그림 없이 풀 수 있어요'를 골라 주세요.",
  changed: "만드는 동안 문항이 바뀌어 새 해설을 넣지 않았어요. 바뀐 문항으로 다시 만들어 주세요.",
  unverified: "검산을 통과한 풀이를 만들지 못했어요. 조건이 원문과 같은지 확인한 뒤 다시 만들어 보세요.",
  source: "문항 글을 제대로 읽지 못했어요. 수식과 조건이 원본과 같은지 비교해 고친 뒤 다시 만들어 주세요.",
  transient: "모델의 응답이 늦거나 끊겨 끝내지 못했어요. 잠시 뒤 다시 만들어 주세요.",
  limit: "모델이 한 번에 처리할 수 있는 길이를 넘었어요. 다른 문항 조각이나 안내 문구가 섞였는지 확인하고 줄인 뒤 다시 만들어 주세요.",
  audience: "선택한 해설 대상이 아직 배우지 않은 방법이 필요했어요. 해설 대상을 바꾼 뒤 다시 만들어 주세요.",
  narration: "해설 문장을 만들지 못했어요. 풀이 단계는 검증되었으니 직접 쓰기로 설명을 작성해 주세요.",
  style: "내 해설 스타일의 풀이 방법 설정에 맞는 풀이를 찾지 못했어요. 내 해설 스타일에서 풀이 방법 선호를 확인한 뒤 다시 만들어 주세요.",
  unknown: "해설을 만드는 중 문제가 생겼어요. 다시 만들어 보고, 되풀이되면 직접 쓰기로 작성해 주세요.",
};

/** Explanations are being made: a problem without one is waiting for its draft. */
export function SolutionPending() {
  return <div className="solution-pending" role="status" aria-label="해설을 만들고 있어요…">
    <p className="solution-pending-title">해설을 만들고 있어요…</p>
    {[64, 100, 82].map((width) => <div className="skeleton-block" key={width} style={{ inlineSize: `${width}%` }} />)}
    <p className="muted">완성되면 이 자리에 바로 나타나요. 그동안 먼저 완성된 문항을 검토할 수 있어요.</p>
  </div>;
}

export function SolutionEmpty({ missed, disabled, onGenerate, onWrite }: {
  /** Why the last generation left this problem without a draft; shown as soon as it failed, mid-job included. */
  readonly missed?: Missed;
  readonly disabled: boolean;
  readonly onGenerate?: () => void;
  readonly onWrite: () => void;
}) {
  return <div className="solution-empty">
    {missed ? <MissedBadge cause={missed.cause} /> : null}
    <h2>{missed ? "해설을 만들지 못했어요" : "아직 해설이 없어요"}</h2>
    {/* The job card names the same reason by kind; the server's sentence here adds the next step. */}
    <p>{missed ? missed.message || MISSED_REASONS[missed.cause] : "해설을 만들거나 직접 쓸 수 있어요."}</p>
    <div className="cluster">
      {onGenerate ? <Button variant="primary" disabled={disabled} onClick={onGenerate}>{missed ? "다시 만들기" : "해설 만들기"}</Button> : null}
      <Button disabled={disabled} onClick={onWrite}>직접 쓰기</Button>
    </div>
  </div>;
}
