import { ParseError } from "katex";
import "katex/dist/katex.min.css";
import { useEffect, useState } from "react";
import type { Diagram, Problem } from "./harness-contracts";
import { CATEGORY_LABELS, diagramAlt, layoutProblem } from "./doc-blocks";
import type { Edition } from "./doc-blocks";
import { endsInDigit, mathMarkup, mathSegments, mathSpeech } from "./math";
import { renderDiagram } from "./client";
import { Notice } from "./ui";
import "./styles/doc-blocks.css";
import "./styles/print-layout.css";

/** Rendered math is drawn aria-hidden (src/math.ts); the element around it is a named math node, so a screen reader
 * and the accessibility tree read the formula as text instead of skipping it (QA 2026-11-21: "일차방정식 의 해를 구하시오"). */
export function MathText({ value }: { readonly value: string }) {
  try {
    const html = mathMarkup(value);
    // biome-ignore lint/security/noDangerouslySetInnerHtml: KaTeX renderToString 출력(trust:false, throwOnError)이며 사용자 원문이 아닌 렌더 결과다.
    return <div className="math-block" role="math" aria-label={mathSpeech(value)} dangerouslySetInnerHTML={{ __html: html }} />;
  } catch (error) {
    if (error instanceof ParseError) {
      return <div className="math-invalid" role="alert">수식 표시를 확인해 주세요: <code>{value}</code></div>;
    }
    throw error;
  }
}

/** Prose with $inline LaTeX$; a segment KaTeX cannot parse is shown as written. A particle set flush against math
 * that ends in a digit ("$2x=8$이다") can read as another number ("80이다"), so only that math gets a small gap
 * before a Hangul syllable; after a letter or a bar ("$\overline{CH}$가") the gap read as a word space. */
export function RichText({ text }: { readonly text: string }) {
  const segments = mathSegments(text);
  return <>{segments.map((segment, index) => {
    const key = segment.start;
    if (!segment.math) return <span key={key}>{segment.value}</span>;
    const next = segments[index + 1];
    const beforeHangul = Boolean(next && !next.math && /^[가-힣]/.test(next.value) && endsInDigit(segment.value));
    try {
      // biome-ignore lint/security/noDangerouslySetInnerHtml: KaTeX renderToString 출력(trust:false, throwOnError)이다.
      return <span key={key} className={beforeHangul ? "math-inline before-hangul" : "math-inline"} role="math" aria-label={mathSpeech(segment.value)} dangerouslySetInnerHTML={{ __html: mathMarkup(segment.value, false) }} />;
    } catch (error) {
      if (error instanceof ParseError) return <code key={key}>{segment.value}</code>;
      throw error;
    }
  })}</>;
}

export function FigureStrip({
  worksheetId,
  problem,
  problemId,
  assets,
}: {
  readonly worksheetId: string;
  readonly problem?: Pick<Problem, "id" | "assets" | "figureCaptions">;
  readonly problemId?: string;
  readonly assets?: Problem["assets"];
}) {
  const actualProblemId = problemId ?? problem?.id;
  const items = assets ?? problem?.assets;
  if (!actualProblemId || !items || items.length === 0) {
    return null;
  }

  return (
    <div className="figure-strip">
      {items.map((asset, index) => {
        const num = index + 1;
        const caption = problem?.figureCaptions?.[asset.id] ?? `그림 ${num}`;
        const src = `/api/worksheets/${encodeURIComponent(worksheetId)}/problems/${encodeURIComponent(actualProblemId)}/assets/${encodeURIComponent(asset.id)}.png`;
        return (
          <figure key={asset.id} className="figure-item">
            <img loading="lazy" alt={`문항 그림 ${num}`} src={src} />
            <figcaption className="figure-caption">{caption}</figcaption>
          </figure>
        );
      })}
    </div>
  );
}

/** Where the problem's own figures are served, for a figure block that shows one again (F8). */
export type AssetUrl = (assetId: string) => string;

export function assetUrl(worksheetId: string, problemId: string): AssetUrl {
  return (assetId) => `/api/worksheets/${encodeURIComponent(worksheetId)}/problems/${encodeURIComponent(problemId)}/assets/${encodeURIComponent(assetId)}.png`;
}

/** A figure block: the server draws the SVG from the spec, the same drawing the exports embed; the problem's own
 * figure is its page crop. */
export function DiagramImage({ diagram, assets }: { readonly diagram: Diagram; readonly assets?: AssetUrl }) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const key = JSON.stringify(diagram);
  const source = diagram.kind === "source";
  useEffect(() => {
    if (source) return;
    let alive = true;
    let objectUrl: string | null = null;
    setFailed(false);
    renderDiagram(JSON.parse(key) as Diagram).then((blob) => {
      if (!alive) return;
      objectUrl = URL.createObjectURL(blob);
      setUrl(objectUrl);
    }).catch(() => { if (alive) setFailed(true); });
    return () => { alive = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [key, source]);
  if (diagram.kind === "source") {
    return assets ? <img className="doc-figure source-figure" src={assets(diagram.assetId)} alt={diagramAlt(diagram)} />
      : <p className="muted">문제의 그림</p>;
  }
  if (failed) return <Notice kind="error">그림을 그리지 못했어요.</Notice>;
  return url ? <img className="doc-figure" src={url} alt={diagramAlt(diagram)} />
    : <p className="muted">그림을 그리는 중…</p>;
}

export function PrintProblem({ problem, edition }: { readonly problem: Problem; readonly edition: Edition }) {
  const solution = problem.solution;
  if (!solution) {
    return (
      <section className="ft-print-problem">
        {/* No approved explanation: the problem keeps its place with the 해설 없음 chip, like the files. */}
        <div className="ft-print-problem-head">
          <span className="ft-print-problem-num">{problem.number}</span>
          <span className="ft-print-chip ft-print-chip-review">해설 없음</span>
        </div>
        <p className="ft-print-question"><RichText text={problem.text} /></p>
      </section>
    );
  }

  const items = layoutProblem(solution, edition);

  return (
    <section className="ft-print-problem">
      <div className="ft-print-problem-head">
        <span className="ft-print-problem-num">{problem.number}</span>
        <span className="ft-print-problem-title"><RichText text={solution.title} /></span>
      </div>
      <div className="ft-print-question">
        <RichText text={problem.text} />
      </div>
      <div className="ft-print-items">
        {items.map((item, idx) => {
          const key = item.id ?? `${item.type}-${idx}`;
          switch (item.type) {
            case "concept":
              return (
                <div key={key} className="ft-print-concept">
                  <span className="ft-print-label">접근</span>
                  <RichText text={item.body} />
                </div>
              );
            case "step":
              return (
                <div key={key} className="ft-print-step">
                  <h4 className="ft-print-step-heading">
                    <span className="ft-print-step-num">{`${item.stepNumber}.`}</span>
                    {item.heading ? <span className="ft-print-step-title"><RichText text={item.heading} /></span> : null}
                  </h4>
                  {item.body.trim() ? (
                    <div className="ft-print-step-body">
                      <RichText text={item.body} />
                    </div>
                  ) : null}
                  {item.latex ? (
                    <div className="ft-print-display-math">
                      <MathText value={item.latex} />
                    </div>
                  ) : null}
                </div>
              );
            case "mistake": {
              const catLabel = item.category ? (CATEGORY_LABELS[item.category as keyof typeof CATEGORY_LABELS] ?? item.category) : "";
              const chipLabel = catLabel ? `주의 · ${catLabel}` : "주의";
              return (
                <div key={key} className="ft-print-mistake">
                  <div className="ft-print-chip ft-print-chip-accent">{chipLabel}</div>
                  {item.body.trim() ? (
                    <div className="ft-print-callout-body">
                      <RichText text={item.body} />
                    </div>
                  ) : null}
                  {item.latex ? (
                    <div className="ft-print-wrong-example">
                      <span className="ft-print-wrong-label">틀린 예</span>
                      <MathText value={item.latex} />
                    </div>
                  ) : null}
                </div>
              );
            }
            case "check":
              return (
                <div key={key} className="ft-print-check">
                  <div className="ft-print-chip ft-print-chip-accent">확인</div>
                  {item.body.trim() ? (
                    <div className="ft-print-callout-body">
                      <RichText text={item.body} />
                    </div>
                  ) : null}
                </div>
              );
            case "answer":
              return (
                <div key={key} className="ft-print-answer-wrap">
                  <div className="ft-print-answer">
                    <span className="ft-print-answer-icon" aria-hidden="true">답</span>
                    <span className="ft-print-answer-text">
                      <RichText text={item.text} />
                    </span>
                  </div>
                </div>
              );
            case "alternative":
              return (
                <div key={key} className="ft-print-step">
                  <h4 className="ft-print-step-heading">
                    <span className="ft-print-step-title">다른 풀이</span>
                  </h4>
                  <div className="ft-print-step-body">
                    <RichText text={item.body} />
                  </div>
                </div>
              );
            case "figure":
              return (
                <figure key={key} className="ft-print-figure">
                  <DiagramImage diagram={item.diagram} />
                  {item.caption ? <figcaption className="ft-print-figure-caption">{item.caption}</figcaption> : null}
                </figure>
              );
            default:
              return (
                <div key={key} className="ft-print-teacher-box">
                  <div className="ft-print-chip ft-print-chip-gray">{item.heading}</div>
                  {item.body.trim() ? (
                    <div className="ft-print-callout-body">
                      <RichText text={item.body} />
                    </div>
                  ) : null}
                </div>
              );
          }
        })}
      </div>
    </section>
  );
}

export function QuickAnswerTable({ problems }: { readonly problems: readonly Problem[] }) {
  const cells: Array<{ number: string; answer: string }> = [];
  for (const p of problems) {
    if (p.solution) {
      cells.push({ number: p.number, answer: p.solution.finalAnswer });
    }
  }

  const rows: Array<Array<{ number: string; answer: string } | null>> = [];
  for (let i = 0; i < cells.length; i += 5) {
    const chunk: Array<{ number: string; answer: string } | null> = cells.slice(i, i + 5);
    while (chunk.length < 5) {
      chunk.push(null);
    }
    rows.push(chunk);
  }

  return (
    <section className="ft-print-quick-answers">
      <h2 className="ft-print-quick-title">빠른 정답</h2>
      <table className="ft-print-quick-table">
        <tbody>
          {rows.map((row, rIdx) => (
            <tr key={`row-${row[0]?.number ?? rIdx}`} className={rIdx % 2 === 1 ? "ft-print-stripe" : ""}>
              {row.map((cell, cIdx) => (
                <td key={cell?.number ?? `empty-${cIdx}`}>
                  {cell ? (
                    <div className="ft-print-quick-cell">
                      <strong className="ft-print-quick-num">{cell.number}</strong>
                      <span className="ft-print-quick-ans">
                        <RichText text={cell.answer} />
                      </span>
                    </div>
                  ) : null}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
