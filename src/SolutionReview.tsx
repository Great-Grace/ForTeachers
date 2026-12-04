import { useEffect, useId, useRef, useState } from "react";
import { BadgeCheck, CircleCheck, CircleX, TriangleAlert } from "lucide-react";
import { stepComplete, unacknowledgedFailures } from "./worksheet-rules";
import { Button } from "./ui";
import { AlertDialog } from "./controls";
import type { Solution } from "./harness-contracts";
import { RichText } from "./DocBlocks";

/** Proof steps are not auto-checked: the teacher confirms each one before the explanation can be approved. */
export function ProofReview({ solution, disabled, onSolution }: {
  readonly solution: Solution;
  readonly disabled: boolean;
  readonly onSolution: (next: Solution) => void;
}) {
  const items = solution.proofReview ?? [];
  if (items.length === 0) return null;
  return <section className="proof-review" aria-label="증명 단계 확인">
    <h3>증명 단계 확인</h3>
    <p className="muted">증명은 자동으로 검산하지 않아요. 단계마다 근거와 논리를 확인해 표시하면 승인할 수 있어요.</p>
    {items.map((item) => <label key={item.id} className="confirm-control">
      <input type="checkbox" checked={item.confirmed} disabled={disabled || solution.status === "approved"}
        onChange={(event) => onSolution({ ...solution, proofReview: items.map((other) =>
          other.id === item.id ? { ...other, confirmed: event.target.checked } : other) })} />
      <span><RichText text={item.text} /></span></label>)}
  </section>;
}

/** Conditions the reader took as meant rather than as printed (a misprint): the solution was checked against that
 * reading, so the teacher compares each with the original before approval (decision 2026-11-25). */
export function SourceReview({ solution, disabled, onSolution }: {
  readonly solution: Solution;
  readonly disabled: boolean;
  readonly onSolution: (next: Solution) => void;
}) {
  const items = solution.sourceReview ?? [];
  if (items.length === 0) return null;
  return <section className="proof-review source-review" aria-label="원문과 다르게 읽은 곳 확인">
    <h3>원문과 다르게 읽은 곳</h3>
    <p className="muted">풀이가 원문을 읽은 방식에서 확인할 점이 있어요. 원문과 비교해 맞으면 표시해 주세요.</p>
    {items.map((item) => <label key={item.id} className="confirm-control">
      <input type="checkbox" checked={item.confirmed} disabled={disabled || solution.status === "approved"}
        onChange={(event) => onSolution({ ...solution, sourceReview: items.map((other) =>
          other.id === item.id ? { ...other, confirmed: event.target.checked } : other) })} />
      <span><RichText text={item.text} /></span></label>)}
  </section>;
}

/** A check's message as the teacher reads it: Korean only. Checks stored before 2026-11-08 carry an English verifier
 * cause ("(원인: Formula could not be decided (unchecked))"); it is dropped, and an all-English message gives way to
 * its status's own sentence. */
function checkMessage(check: Solution["checks"][number]): string {
  const message = check.message.replace(/\s*\(원인: [^가-힣]*\)\s*$/, "");
  if (/[가-힣]/.test(message) && !/[A-Za-z]{3,}/.test(message.replace(/\$[^$]*\$/g, ""))) return message;
  return check.status === "pass" ? "원문의 조건과 풀이가 일치하는지 확인했어요."
    : check.status === "fail" ? "원문의 조건과 풀이가 일치하지 않아요. 해당 풀이와 정답을 고쳐 주세요."
    : "이 풀이를 자동으로 확인하지 못했어요. 원문의 조건과 정답을 직접 검토해 주세요.";
}

/** Verification checks plus the approve / revoke footer, including the override for failed checks. */
export function ReviewPanel({ solution, disabled, mustSave, figureUnconfirmed = false, onNext, onCheckFigure, onSolution }: {
  readonly solution: Solution;
  readonly disabled: boolean;
  readonly mustSave: boolean;
  /** The problem's figure facts are not confirmed yet (the draft was made from them): approval waits. */
  readonly figureUnconfirmed?: boolean;
  /** The next problem still to approve, offered once this one is approved. */
  readonly onNext?: () => void;
  /** Opens this problem's figure conditions on 문항 확인 (a draft made from unconfirmed facts waits for them). */
  readonly onCheckFigure?: () => void;
  readonly onSolution: (next: Solution) => void;
}) {
  const [acknowledge, setAcknowledge] = useState(false);
  // Approving or cancelling replaces the pressed button, so focus has to move to the control that replaces it (5.8).
  const [focusAfterReview, setFocusAfterReview] = useState<"approved" | "draft" | null>(null);
  const reviewRef = useRef<HTMLElement>(null);

  useEffect(() => {
    if (focusAfterReview === null) return;
    const panel = reviewRef.current;
    const target = focusAfterReview === "approved"
      ? (panel?.querySelector<HTMLButtonElement>("button.review-next") ?? panel?.querySelector<HTMLButtonElement>("button.review-revoke"))
      : panel?.querySelector<HTMLButtonElement>("button.review-approve");
    target?.focus();
    setFocusAfterReview(null);
  }, [focusAfterReview]);

  const unackFailures = unacknowledgedFailures(solution);
  const unackFailIds = unackFailures.flatMap((check) => (check.id ? [check.id] : []));
  const hasNullFail = unackFailures.some((check) => !check.id);
  const approvable = solution.finalAnswer.trim().length > 0 && solution.steps.length > 0
    && solution.steps.every(stepComplete)
    && unackFailures.length === 0
    && !figureUnconfirmed
    && (solution.proofReview ?? []).every((item) => item.confirmed)
    && (solution.sourceReview ?? []).every((item) => item.confirmed);

  const reasonId = useId();
  // Why 승인 is off, said where the button is: a disabled button gave no reason when a check had failed (QA 2026-11-08).
  const blockedReason = mustSave ? "고친 내용을 먼저 저장한 뒤 승인해 주세요."
    : unackFailures.length > 0 ? `자동 검산에서 맞지 않는 곳이 ${unackFailures.length}건 있어 바로 승인할 수 없어요. 수식과 정답을 고치거나, 검산이 틀렸다고 판단되면 '내 판단으로 승인'을 눌러 주세요.`
    : !solution.finalAnswer.trim() || solution.steps.length === 0 || !solution.steps.every(stepComplete) ? "비어 있는 풀이 줄이나 정답이 있어 승인할 수 없어요. 채우거나 지워 주세요."
    : !(solution.proofReview ?? []).every((item) => item.confirmed) ? "증명 단계를 모두 확인해야 승인할 수 있어요."
    : !(solution.sourceReview ?? []).every((item) => item.confirmed) ? "원문과 다르게 읽은 곳을 원문과 비교해 확인해야 승인할 수 있어요."
    : null;

  return <>
    <section className="review-panel" ref={reviewRef} aria-label="내보내기 전에 확인해 주세요">
      <h3>내보내기 전에 확인해 주세요</h3>
      <ul className="check-list">{solution.checks.map((check) => {
        const isAcknowledged = check.status === "fail" && Boolean(check.id && solution.acknowledgedChecks.includes(check.id));
        const word = check.status === "pass" ? "검산됨" : isAcknowledged ? "교사 확인함" : check.status === "fail" ? "맞지 않음" : "검토 필요";
        const message = checkMessage(check);
        // Amber means the teacher must look; red only for a check that failed (DESIGN 2).
        return <li key={check.id ?? message} className={`check-row ${isAcknowledged ? "acknowledged" : check.status}`}>
          {check.status === "pass" ? <CircleCheck size={16} strokeWidth={1.75} aria-hidden />
            : check.status === "fail" && !isAcknowledged ? <CircleX size={16} strokeWidth={1.75} aria-hidden />
            : <TriangleAlert size={16} strokeWidth={1.75} aria-hidden />}
          <span className="check-word">{word}</span><span className="check-message">{message}</span></li>;
      })}</ul>
      {solution.status === "approved" ? <>
        <p className="approved-line"><BadgeCheck size={20} strokeWidth={1.75} aria-hidden />승인했어요. 고치면 다시 승인해야 해요.</p>
        <div className="cluster">
          {onNext ? <Button className="review-next" variant="primary" onClick={onNext}>다음 검토할 문항</Button> : null}
          <Button className="review-revoke" variant="quiet" disabled={disabled}
            onClick={() => { setFocusAfterReview("draft"); onSolution({ ...solution, status: "draft" }); }}>승인 취소</Button>
        </div>
      </> : <>
        {figureUnconfirmed ? <div className="figure-unconfirmed" role="status">
          <p className="muted" id={reasonId}>그림에서 읽은 조건을 확인해야 승인할 수 있어요. 문항 확인에서 그림과 비교해 조건이 맞는지 표시해 주세요.</p>
          {onCheckFigure ? <Button className="review-check-figure" onClick={onCheckFigure}>그림 조건 확인으로</Button> : null}
        </div> : <p className={blockedReason ? "review-blocked" : "muted"} id={reasonId} role={blockedReason ? "status" : undefined}>
          {blockedReason ?? "정답·조건·설명 흐름을 직접 확인한 뒤 승인해 주세요."}</p>}
        <div className="cluster">
          <Button className="review-approve" variant="primary" disabled={disabled || mustSave || !approvable}
            aria-describedby={reasonId}
            onClick={() => { setFocusAfterReview("approved"); onSolution({ ...solution, status: "approved" }); }}>확인하고 이 문항 승인</Button>
          {/* The way past a failed check sits beside the button it unlocks, not under a generic line (QA 2026-11-08). */}
          {unackFailures.length > 0 && !mustSave ? <Button disabled={disabled || hasNullFail || unackFailIds.length === 0}
            onClick={() => setAcknowledge(true)}>검산 경고를 확인하고 내 판단으로 승인</Button> : null}
        </div>
      </>}
    </section>

    <AlertDialog open={acknowledge} title={`검산 경고 ${unackFailIds.length}건을 확인했나요?`}
      description="내 판단으로 이 문항을 승인해요. 이 기록은 교사용 해설지에 남아요."
      confirmLabel="내 판단으로 승인" onCancel={() => setAcknowledge(false)}
      onConfirm={() => {
        setAcknowledge(false);
        setFocusAfterReview("approved");
        onSolution({ ...solution, status: "approved", acknowledgedChecks: [...solution.acknowledgedChecks, ...unackFailIds] });
      }} />
  </>;
}
