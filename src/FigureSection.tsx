import { useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { changeProblem } from "./worksheet-rules";
import type { Problem } from "./client";
import { AlertDialog, StatusBadge } from "./controls";
import { Button, IconButton } from "./ui";
import { RichText } from "./DocBlocks";
import { GraphChoiceEditor } from "./GraphChoiceEditor";

/** The first words of a condition for a dialog title, never a whole formula. */
export function shorten(text: string, limit = 40): string {
  const trimmed = text.trim();
  return trimmed.length > limit ? `${trimmed.slice(0, limit - 1)}…` : trimmed;
}

/** What the section says while conditions are still to be written or confirmed. */
function FigureHint({ problem, hasFacts }: { readonly problem: Problem; readonly hasFacts: boolean }) {
  if (!hasFacts && !problem.graphChoice && problem.needsFigure) return <p className="muted">조건을 적지 않으면 이 문항의 해설은 만들 수 없어요. 풀이에 그림이 필요 없으면 아래에서 '그림 없이 풀 수 있어요'를 골라 주세요.</p>;
  if (!problem.figureFactsConfirmed && problem.needsFigure) return <p className="muted">확인 전에도 이 조건으로 해설 초안을 만들어요. 그림과 비교해 확인해야 승인할 수 있어요.</p>;
  return null;
}

/** The conditions read from the figure, one editable line each. */
function FigureFacts({ facts, disabled, onEdit, onRemove }: {
  readonly facts: readonly string[];
  readonly disabled: boolean;
  readonly onEdit: (next: string[]) => void;
  readonly onRemove: (index: number) => void;
}) {
  return <div className="figure-facts">
    {facts.length ? facts.map((fact, index) => (
      // biome-ignore lint/suspicious/noArrayIndexKey: facts are plain strings edited in place; inputs are controlled
      <div className="figure-fact" key={index}>
        <div className="figure-fact-row">
          <input className="math-input" value={fact} maxLength={300} disabled={disabled} aria-label={`그림 조건 ${index + 1}`}
            onChange={(event) => onEdit(facts.map((item, at) => at === index ? event.target.value : item))} />
          <IconButton label={`그림 조건 ${index + 1} 삭제`} disabled={disabled} onClick={() => onRemove(index)}>
            <Trash2 size={20} strokeWidth={1.75} aria-hidden /></IconButton>
        </div>
        {fact.includes("$") ? <div className="rich-preview"><RichText text={fact} /></div> : null}
      </div>)) : <p className="muted">아직 적은 조건이 없어요.</p>}
  </div>;
}

/** Asks before a condition with words in it goes. */
function RemoveFactDialog({ facts, removing, onCancel, onConfirm }: {
  readonly facts: readonly string[];
  readonly removing: number | null;
  readonly onCancel: () => void;
  readonly onConfirm: () => void;
}) {
  const at = removing ?? 0;
  return <AlertDialog open={removing !== null} tone="danger" title={`그림 조건 ${at + 1}을 삭제할까요?`}
    description={`‘${shorten(facts[at] ?? "")}’ 조건이 지워져요. 지운 조건은 다시 적어야 해요.`}
    confirmLabel="조건 삭제" onCancel={onCancel} onConfirm={onConfirm} />;
}

export function FigureSection({ problem, disabled, confirmDisabled, onChange }: {
  readonly problem: Problem;
  readonly disabled: boolean;
  /** Confirming the facts unchanged keeps an existing explanation (it only drops the unconfirmed mark), so the
   * confirmation stays available while the fields are frozen behind "문항 고치기". */
  readonly confirmDisabled: boolean;
  readonly onChange: (problem: Problem) => void;
}) {
  const facts = problem.figureFacts;
  const hasFacts = facts.some((fact) => fact.trim());
  const edit = (next: string[]) => onChange(changeProblem(problem, { figureFacts: next, figureFactsConfirmed: false }));
  // A condition with words in it asks before it goes (U: same as deleting a worksheet); an empty line just goes.
  const [removing, setRemoving] = useState<number | null>(null);
  const remove = (index: number) => edit(facts.filter((_, at) => at !== index));
  return <section className="figure-section">
    <div className="figure-section-head"><h3>그림 조건</h3>
      {problem.figureFactsConfirmed ? <StatusBadge status="figureConfirmed" /> : <StatusBadge status="figure" />}</div>
    <p className="muted">그림에 표시된 길이·각·점·관계만 적어 주세요. 이 조건으로 푼 답이 그림을 직접 본 풀이와 같을 때만 해설을 내요.</p>
    <FigureHint problem={problem} hasFacts={hasFacts} />
    {problem.figureNote ? <p className="figure-note">{problem.figureNote}</p> : null}
    <FigureFacts facts={facts} disabled={disabled} onEdit={edit}
      onRemove={(index) => facts[index].trim() ? setRemoving(index) : remove(index)} />
    {facts.length < 20 ? <Button disabled={disabled} onClick={() => edit([...facts, ""])}><Plus size={20} strokeWidth={1.75} aria-hidden />조건 추가</Button> : null}
    {problem.graphChoice ? <GraphChoiceEditor graph={problem.graphChoice} disabled={disabled}
      onChange={(graphChoice) => onChange(changeProblem(problem, { graphChoice, figureFactsConfirmed: false }))} /> : null}
    <label className="confirm-control"><input type="checkbox" checked={!problem.needsFigure} disabled={disabled}
      onChange={(event) => onChange(changeProblem(problem, { needsFigure: !event.target.checked, figureFactsConfirmed: false, confirmed: false }))} />
      <span>그림 없이 풀 수 있어요</span></label>
    <label className="confirm-control"><input type="checkbox" checked={problem.figureFactsConfirmed} disabled={confirmDisabled || !(hasFacts || problem.graphChoice)}
      onChange={(event) => {
        if (!event.target.checked) { onChange(changeProblem(problem, { figureFactsConfirmed: false })); return; }
        onChange(changeProblem(problem, { figureFacts: facts.filter((fact) => fact.trim()), figureFactsConfirmed: true }));
      }} /><span>그림과 비교했고, 조건이 맞아요</span></label>
    <RemoveFactDialog facts={facts} removing={removing} onCancel={() => setRemoving(null)}
      onConfirm={() => { if (removing !== null) remove(removing); setRemoving(null); }} />
  </section>;
}
