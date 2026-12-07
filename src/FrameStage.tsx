import { useState } from "react";
import { Check } from "lucide-react";
import { audiences, frames } from "./catalog";
import { problemLabel } from "./worksheet-rules";
import type { Audience, Worksheet } from "./client";
import { AlertDialog } from "./controls";
import { AgentNote } from "./AgentStatus";
import { Button, Notice } from "./ui";
import { emptyNeedsText } from "./worksheet-stage";
import type { ViewProps } from "./worksheet-stage";

const schools = ["중학교", "고등학교"] as const;

export type FrameViewProps = Pick<ViewProps, "worksheet" | "locked" | "capabilities" | "onChange" | "onGenerate" | "onStage" | "onSelect">;

export function FrameView({ worksheet, locked, capabilities, onChange, onGenerate, onStage, onSelect }: FrameViewProps) {
  const [pendingFrame, setPendingFrame] = useState<Worksheet["frame"] | null>(null);
  const [pendingAudience, setPendingAudience] = useState<Audience | null>(null);
  const hasSolutions = worksheet.problems.some((problem) => problem.solution);
  const confirmed = worksheet.problems.length > 0 && worksheet.problems.every((item) => item.confirmed && item.text.trim());
  const unconfirmed = worksheet.problems.filter((item) => !item.confirmed || !item.text.trim());
  // A figure with nothing read from it cannot be solved safely; facts read but not yet confirmed give a draft the
  // teacher must confirm before approving (FIGURE_PROBLEMS_SPEC §7).
  const unconfirmedFigure = (item: Worksheet["problems"][number]) => item.needsFigure && !item.figureFactsConfirmed;
  const figureFactsMissing = worksheet.problems.filter((item) => !item.solution && unconfirmedFigure(item) && !item.figureFacts.length && !item.graphChoice);
  const figureFactsUnconfirmed = worksheet.problems.filter((item) => unconfirmedFigure(item) && (item.figureFacts.length > 0 || item.graphChoice));
  const emptyToFill = emptyNeedsText(worksheet);
  const applyFrame = (frame: Worksheet["frame"]) => onChange({ ...worksheet, frame, problems: worksheet.problems.map((problem) => ({ ...problem, solution: null })) });
  const applyAudience = (audience: Audience) => onChange({ ...worksheet, audience, problems: worksheet.problems.map((problem) => ({ ...problem, solution: null })) });
  const toMake = worksheet.problems.filter((item) => !item.solution).length;
  const blocking = [
    !worksheet.audience || worksheet.audience === "auto"
      ? { key: "audience", title: "해설 대상을 골라 주세요", body: "시험지의 학년과 학기를 고르면 그 눈높이로 설명해요.", action: null }
      : null,
    !confirmed
      ? { key: "confirm", title: "확인하지 않은 문항이 있어요", body: `${unconfirmed.map(problemLabel).join(", ")}을 확인해야 해설을 만들 수 있어요.${emptyToFill ? " 빈 문항은 내용을 채우거나 삭제해 주세요." : ""}`, action: "문항 확인으로" }
      : null,
    figureFactsMissing.length
      ? { key: "figure", title: "그림 조건이 없는 문항이 있어요", body: `${figureFactsMissing.map(problemLabel).join(", ")}은 그림 조건을 적고 확인하거나 '그림 없이 풀 수 있어요'를 골라야 해설을 만들 수 있어요.`, action: "그림 조건 적기" }
      : null,
    figureFactsUnconfirmed.length
      ? { key: "figureUnconfirmed", title: "그림에서 읽은 조건을 아직 확인하지 않은 문항이 있어요", body: `${figureFactsUnconfirmed.map(problemLabel).join(", ")}은 해설을 만들지만, 그림과 비교해 조건을 확인해야 승인할 수 있어요.`, action: "그림 조건 확인으로" }
      : null,
    !capabilities.generation
      ? { key: "capability", title: "해설 제작을 사용할 수 없어요", body: capabilities.reason ?? "서버의 생성 연결 설정이 필요해요.", action: null }
      : null,
  ].filter((item): item is NonNullable<typeof item> => item !== null);
  const goTo = (key: string) => {
    if (key === "confirm") { onSelect(unconfirmed[0]?.id ?? null); onStage("problems"); }
    if (key === "figure") { onSelect(figureFactsMissing[0]?.id ?? null); onStage("problems"); }
    if (key === "figureUnconfirmed") { onSelect(figureFactsUnconfirmed[0]?.id ?? null); onStage("problems"); }
  };
  return <section className="frame-section">
    <h2 tabIndex={-1}>해설지 양식</h2>
    <div className="field-row">
      <label className="field">해설 대상
        <select disabled={locked} value={worksheet.audience}
          onChange={(event) => {
            const audience = event.target.value as Audience;
            if (audience === worksheet.audience) return;
            if (hasSolutions) setPendingAudience(audience); else applyAudience(audience);
          }}>
          {audiences.filter((item) => item.school === null).map((item) =>
            <option key={item.id} value={item.id} disabled>{item.label}</option>)}
          {schools.map((school) => <optgroup key={school} label={school}>
            {audiences.filter((item) => item.school === school).map((item) =>
              <option key={item.id} value={item.id}>{item.label}</option>)}
          </optgroup>)}
        </select>
        <span className="field-hint">고른 학년까지 배우는 방법으로 풀고, 문항마다 그 문항을 배우는 학기 눈높이로 설명해요. 개정 전 시험지도 학년으로 고르면 돼요.</span>
      </label>
    </div>
    <fieldset className="frame-cards" disabled={locked}>
      <legend>설명 구조</legend>
      {frames.map((frame) => <label key={frame.id} className={`frame-option ${worksheet.frame === frame.id ? "selected" : ""}`}>
        <input type="radio" name="frame" className="sr-only" checked={worksheet.frame === frame.id}
          onChange={() => { if (worksheet.frame === frame.id) return; if (hasSolutions) setPendingFrame(frame.id); else applyFrame(frame.id); }} />
        <span className="frame-option-head"><strong>{frame.name}</strong>
          <span className="frame-check" aria-hidden="true">{worksheet.frame === frame.id ? <Check size={14} strokeWidth={2.5} /> : null}</span></span>
        <span className="frame-option-desc">{frame.description}</span>
        <ol className="frame-miniature" aria-label={`${frame.name} 구성`}>
          {frame.blocks.map((block) => <li key={block}>{block}</li>)}
        </ol>
      </label>)}
    </fieldset>
    <div className="blocking-list">{blocking.map((item) => <Notice key={item.key} title={item.title}>
      <div className="notice-row"><span>{item.body}</span>
        {item.action ? <Button variant="quiet" onClick={() => goTo(item.key)}>{item.action}</Button> : null}</div>
    </Notice>)}</div>
    {toMake > 0 ? <AgentNote /> : null}
    <div className="stage-footer"><Button onClick={() => onStage("problems")}>문항으로 돌아가기</Button>
      {toMake === 0 && worksheet.problems.length ? <Button variant="primary" onClick={() => onStage("document")}>해설 편집으로</Button>
        : <Button variant="primary" disabled={locked || !capabilities.generation || !confirmed || worksheet.audience === "auto"}
          onClick={onGenerate}>{toMake < worksheet.problems.length ? `남은 ${toMake}문항 해설 만들기` : "해설 만들기"}</Button>}</div>
    <AlertDialog open={pendingFrame !== null} title="해설지를 새로 만들까요?"
      description="양식을 바꾸면 지금 해설 대신 새 해설을 만들어요. 고친 내용이 필요하면 먼저 내보내 주세요."
      confirmLabel="새로 만들기" onCancel={() => setPendingFrame(null)}
      onConfirm={() => { const frame = pendingFrame; setPendingFrame(null); if (frame) applyFrame(frame); }} />
    <AlertDialog open={pendingAudience !== null} title="해설 대상을 바꿀까요?"
      description="대상을 바꾸면 지금 해설 대신 새 대상에 맞춘 해설을 만들어요. 고친 내용이 필요하면 먼저 내보내 주세요."
      confirmLabel="새로 만들기" onCancel={() => setPendingAudience(null)}
      onConfirm={() => { const audience = pendingAudience; setPendingAudience(null); if (audience) applyAudience(audience); }} />
  </section>;
}

