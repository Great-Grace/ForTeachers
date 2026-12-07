import { useEffect, useRef, useState } from "react";
import { LoaderCircle } from "lucide-react";
import { ApiError, getSolutionMethods, sendMethodFeedback } from "./client";
import type { SolutionMethods } from "./client";
import { Badge } from "./controls";
import { Button } from "./ui";

/* The solution paths the engine weighed for a generated explanation (ADR-012 §4): the chosen one and the other
   candidates. A teacher's pick here is applied to the style at once; the toast says where to undo it. */

export const METHOD_FEEDBACK_DONE = "다음 해설부터 반영해요. 내 해설 스타일에서 되돌릴 수 있어요.";
const names = (methods: readonly { name: string }[]) => methods.map((item) => item.name).join(", ");
/** "로" after a vowel or ㄹ, "으로" after any other final consonant; a name ending outside Hangul takes "로". */
export function roParticle(name: string): "로" | "으로" {
  const code = name.charCodeAt(name.length - 1);
  if (code < 0xac00 || code > 0xd7a3) return "로";
  const final = (code - 0xac00) % 28;
  return final === 0 || final === 8 ? "로" : "으로";
}

export function MethodsPanel({ worksheetId, problemId, generationId, disabled, onToast }: {
  readonly worksheetId: string;
  readonly problemId: string;
  /** The engine run the explanation came from; the panel is only rendered when there is one. */
  readonly generationId: string;
  readonly disabled: boolean;
  readonly onToast: (message: string) => void;
}) {
  const [data, setData] = useState<SolutionMethods | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [sent, setSent] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const done = useRef<HTMLParagraphElement>(null);
  // The buttons are spent once a choice is sent; the keyboard moves to the line that says what was chosen.
  useEffect(() => { if (sent) done.current?.focus({ preventScroll: true }); }, [sent]);

  // Loaded when the problem (or its generation) comes into view, never with the worksheet: most problems are
  // never asked about. A regenerated explanation (new generationId) and 다시 불러오기 (attempt) load again.
  // biome-ignore lint/correctness/useExhaustiveDependencies: generationId and attempt are triggers, not inputs.
  useEffect(() => {
    let live = true;
    setData(null); setFailed(false); setSent(null); setError(null);
    getSolutionMethods(worksheetId, problemId).then(
      (result) => { if (live) setData(result); },
      () => { if (live) setFailed(true); },
    );
    return () => { live = false; };
  }, [worksheetId, problemId, generationId, attempt]);

  const send = async (key: string, choice: Parameters<typeof sendMethodFeedback>[2]) => {
    if (busy || disabled) return;
    setBusy(key); setError(null);
    try {
      await sendMethodFeedback(worksheetId, problemId, choice);
      setSent(key);
      onToast(METHOD_FEEDBACK_DONE);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "반영하지 못했어요. 다시 시도해 주세요.");
    } finally {
      setBusy(null);
    }
  };

  if (failed) return <section className="methods-panel" aria-label="풀이 방법">
    <h3>풀이 방법</h3>
    <p className="muted">풀이 방법을 불러오지 못했어요.</p>
    <Button variant="quiet" onClick={() => setAttempt((value) => value + 1)}>다시 불러오기</Button>
  </section>;
  if (!data) return <section className="methods-panel" aria-label="풀이 방법">
    <h3>풀이 방법</h3>
    <p className="muted methods-loading" role="status"><LoaderCircle size={16} strokeWidth={1.75} aria-hidden className="spin" />풀이 방법을 확인하고 있어요…</p>
  </section>;
  // A run without a recorded path (an older generation, or a manual rewrite) has nothing to show.
  if (!data.selected && data.others.length === 0) return null;

  const chosenName = data.selected ? names(data.selected.methods) || data.selected.name : "";
  const sentLine = (key: string) => {
    if (key === "avoid") return `‘${chosenName}’ 방법은 다음 해설부터 덜 골라요. 내 해설 스타일에서 되돌릴 수 있어요.`;
    const path = data.others.find((item) => item.id === key);
    return path ? `‘${path.name}’ 방법을 다음 해설부터 더 자주 골라요. 내 해설 스타일에서 되돌릴 수 있어요.` : METHOD_FEEDBACK_DONE;
  };
  return <section className="methods-panel" aria-label="풀이 방법">
    <h3>풀이 방법</h3>
    {data.selected ? <div className="methods-chosen">
      <p>이 해설은 <strong>{chosenName}</strong>{roParticle(chosenName)} 풀었어요.</p>
      <Button variant="quiet" disabled={disabled || busy !== null || sent !== null} aria-busy={busy === "avoid" || undefined}
        onClick={() => void send("avoid", { choice: "avoid" })}>
        {busy === "avoid" ? <LoaderCircle size={16} strokeWidth={1.75} aria-hidden className="spin" /> : null}이 방법은 피하고 싶어요</Button>
    </div> : null}
    {data.others.length ? <>
      <p className="muted">다른 후보 풀이예요. 고르면 다음 해설부터 그 방법을 더 자주 써요.</p>
      <ul className="methods-others">{data.others.map((path) => <li key={path.id} className="methods-path">
        <div className="methods-path-head">
          <strong>{path.name}</strong>
          <Badge tone={path.verified ? "success" : "warning"}>{path.verified ? "검산됨" : "검토 필요"}</Badge>
        </div>
        {path.methods.length ? <span className="muted">{names(path.methods)}</span> : null}
        <Button disabled={disabled || busy !== null || sent !== null} aria-busy={busy === path.id || undefined}
          onClick={() => void send(path.id, { choice: "prefer", pathId: path.id })}>
          {busy === path.id ? <LoaderCircle size={16} strokeWidth={1.75} aria-hidden className="spin" /> : null}다음엔 이 방법으로</Button>
      </li>)}</ul>
    </> : null}
    {sent ? <p ref={done} className="methods-done" role="status" tabIndex={-1}>{sentLine(sent)}</p> : null}
    {error ? <p className="methods-error" role="alert">{error}</p> : null}
  </section>;
}
