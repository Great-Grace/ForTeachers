import type { GraphChoice } from "./harness-contracts";

const SHAPE_OPTIONS = {
  start: [["negative", "음수"], ["zero", "0"], ["positive", "양수"]],
  endVsStart: [["lower", "더 낮다"], ["equal", "같다"], ["higher", "더 높다"]],
  monotonic: [["increasing", "증가"], ["decreasing", "감소"], ["none", "증가·감소가 바뀜"]],
} as const;
const CONCAVITY_OPTIONS: readonly (readonly [string, string])[] = [
  ["up", "아래로 볼록"], ["down", "위로 볼록"], ["line", "직선"],
  ["up,down", "아래로 볼록 → 위로 볼록"], ["down,up", "위로 볼록 → 아래로 볼록"],
];

export function GraphChoiceEditor({ graph, disabled, onChange }: { readonly graph: GraphChoice; readonly disabled: boolean; readonly onChange: (graph: GraphChoice) => void }) {
  const setChoice = (index: number, update: Partial<GraphChoice["choices"][number]>) =>
    onChange({ ...graph, choices: graph.choices.map((choice, at) => at === index ? { ...choice, ...update } : choice) });
  const concavityValue = (concavity: readonly string[]) => concavity.join(",");
  return <div className="graph-choice"><h4>그래프 선지</h4>
    <p className="muted">선지 그래프마다 그림과 비교해 주세요. 풀이로 구한 함수의 개형을 계산해 모두 맞는 선지 하나를 답으로 골라요.</p>
    <div className="graph-range">
      <label className="field narrow">변수<input value={graph.variable} maxLength={20} disabled={disabled} onChange={(event) => onChange({ ...graph, variable: event.target.value })} /></label>
      <label className="field narrow">범위 시작<input value={graph.rangeStart} maxLength={40} disabled={disabled} onChange={(event) => onChange({ ...graph, rangeStart: event.target.value })} /></label>
      <span className="graph-tilde" aria-hidden="true">~</span>
      <label className="field narrow">범위 끝<input value={graph.rangeEnd} maxLength={40} disabled={disabled} onChange={(event) => onChange({ ...graph, rangeEnd: event.target.value })} /></label>
    </div>
    {graph.choices.map((choice, index) => <div className="graph-choice-row" key={choice.label}>
      <span className="graph-choice-label">{choice.label}</span>
      <label className="field narrow">시작값<select value={choice.start} disabled={disabled} onChange={(event) => setChoice(index, { start: event.target.value as typeof choice.start })}>
        {SHAPE_OPTIONS.start.map(([value, text]) => <option key={value} value={value}>{text}</option>)}</select></label>
      <label className="field narrow">끝 값<select value={choice.endVsStart} disabled={disabled} onChange={(event) => setChoice(index, { endVsStart: event.target.value as typeof choice.endVsStart })}>
        {SHAPE_OPTIONS.endVsStart.map(([value, text]) => <option key={value} value={value}>{text}</option>)}</select></label>
      <label className="field narrow">증감<select value={choice.monotonic} disabled={disabled} onChange={(event) => setChoice(index, { monotonic: event.target.value as typeof choice.monotonic })}>
        {SHAPE_OPTIONS.monotonic.map(([value, text]) => <option key={value} value={value}>{text}</option>)}</select></label>
      <label className="field narrow">볼록<select value={concavityValue(choice.concavity)} disabled={disabled}
        onChange={(event) => setChoice(index, { concavity: event.target.value.split(",") as typeof choice.concavity })}>
        {CONCAVITY_OPTIONS.some(([value]) => value === concavityValue(choice.concavity)) ? null
          : <option value={concavityValue(choice.concavity)}>{choice.concavity.join(" → ")}</option>}
        {CONCAVITY_OPTIONS.map(([value, text]) => <option key={value} value={value}>{text}</option>)}</select></label>
    </div>)}
  </div>;
}
