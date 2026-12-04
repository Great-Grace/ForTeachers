import type { Diagram, DocBlock, Solution } from "./harness-contracts";
import { mathSegments } from "./math";

export type Edition = "student" | "teacher";

export const KIND_LABELS: Record<DocBlock["kind"], string> = {
  concept: "핵심 개념",
  step: "풀이",
  answer: "정답",
  check: "확인",
  mistake: "자주 하는 실수",
  teacher_note: "교사용 메모",
  figure: "그림",
  alternative: "다른 풀이",
};

export const CATEGORY_LABELS: Record<NonNullable<DocBlock["category"]>, string> = {
  concept: "개념 오해",
  condition: "조건·범위 누락",
  case: "경우 누락",
  direction: "부등식 방향·부호",
  reading: "문제 해석",
  arithmetic: "계산 실수",
};

const STATUS_HEADINGS: Record<"pass" | "warning" | "fail", string> = {
  pass: "확인",
  warning: "주의",
  fail: "실패",
};

/** Characters of a problem the rail line carries; the rail's CSS clamps the rest of the width. */
export const RAIL_PREVIEW_CHARS = 80;

/** One line of a problem for the rail: whitespace collapsed and a trailing "..." dropped, because the rail's own
 * ellipsis marks the cut, and a text that already ended with dots showed two in a row ("…입니다...…") (QA AB).
 * Past the budget the line is cut at a segment boundary: plain text at the character, a formula only whole, so no
 * `$…$` span is ever split and no fragment of a formula reaches the rail (QA 2026-11-18). A formula that does not
 * fit is left out and the line ends in "…"; a text that opens with a formula longer than the budget keeps it. */
export function railPreview(text: string, limit = RAIL_PREVIEW_CHARS): string {
  const line = text.replace(/\s+/g, " ").trim().replace(/[.…]{2,}$/, "").replace(/\.{3,}/g, "…");
  if (line.length <= limit) return line;
  const segments = mathSegments(line);
  let out = "";
  for (let at = 0; at < segments.length; at += 1) {
    const raw = line.slice(segments[at].start, segments[at + 1]?.start ?? line.length);
    if (out.length + raw.length <= limit) { out += raw; continue; }
    if (!segments[at].math) out += raw.slice(0, limit - out.length);
    else if (!out) out = raw;
    break;
  }
  return `${out.trimEnd()}…`;
}

export function editionBlocks(blocks: DocBlock[], edition: Edition): DocBlock[] {
  if (edition === "teacher") {
    return blocks;
  }
  return blocks.filter((block) => block.edition === "both");
}

/** Teacher notes copied from verification checks are listed in the review panel, not as document blocks. An edit
 * replaces those checks, so their notes leave the document with them; otherwise every unsaved edit would turn the
 * old check messages into visible 교사용 메모 blocks (server: worksheets.check_notes does the same on save). */
export function withoutCheckNotes(blocks: DocBlock[] | undefined, checks: Solution["checks"]): DocBlock[] | undefined {
  const ids = new Set(checks.flatMap((check) => (check.id ? [check.id] : [])));
  if (!blocks || ids.size === 0) return blocks;
  return blocks.filter((block) => !(block.kind === "teacher_note" && block.id != null && ids.has(block.id)));
}

export function withDocument(solution: Solution, blocks: DocBlock[]): Solution {
  const steps = blocks
    .filter((block) => block.kind === "step")
    .map((block) => ({
      id: block.id,
      heading: block.heading ?? "",
      body: block.body,
      latex: block.latex ?? null,
    }));

  const answerBlock = blocks.find((block) => block.kind === "answer");
  const finalAnswer = answerBlock ? answerBlock.body : "";

  return {
    ...solution,
    document: blocks,
    steps,
    finalAnswer,
  };
}

export function solutionDocument(solution: Solution): DocBlock[] {
  if (solution.document && solution.document.length > 0) {
    return solution.document;
  }

  const blocks: DocBlock[] = [];

  for (const step of solution.steps) {
    blocks.push({
      id: step.id ?? null,
      kind: "step",
      edition: "both",
      heading: step.heading,
      body: step.body,
      latex: step.latex ?? null,
      edited: false,
      locked: false,
    });
  }

  blocks.push({
    id: "answer",
    kind: "answer",
    edition: "both",
    body: solution.finalAnswer,
    edited: false,
    locked: false,
  });

  for (const check of solution.checks) {
    blocks.push({
      id: check.id ?? null,
      kind: "teacher_note",
      edition: "teacher",
      heading: STATUS_HEADINGS[check.status],
      body: check.message,
      edited: false,
      locked: false,
    });
  }

  return blocks;
}

export const FRAME_NAMES: Record<string, string> = {
  standard: "기본 해설",
  lesson: "수업 설명",
  mistakes: "오답 대비",
};

/** The line under an explanation figure: a stage of an evolving figure names what it adds, so the student can tell
 * the frames apart; the given figure and the graph figures need none here (their caption is in the image). */
export function diagramCaption(diagram: Diagram): string {
  if (diagram.kind !== "scene" || diagram.frame === 0) return "";
  return diagram.stages[diagram.frame]?.caption || `${diagram.frame}단계 그림`;
}

const SUPERSCRIPT: Record<string, string> = {
  "0": "⁰", "1": "¹", "2": "²", "3": "³", "4": "⁴", "5": "⁵", "6": "⁶", "7": "⁷", "8": "⁸", "9": "⁹", "-": "⁻",
};

const superscript = (value: string) => [...value].map((char) => SUPERSCRIPT[char] ?? char).join("");

/** An open-grammar formula as alt text reads it: no raw `^2`, `*`, `sqrt()` or `pi` (R13). */
export function readableFormula(text: string): string {
  let out = text.replace(/\s+/g, "").replace(/\bpi\b/g, "π").replace(/sqrt\(/g, "√(");
  out = out.replace(/\^\{([^{}]+)\}/g, (_match, power: string) => superscript(power)).replace(/\^(-?\d+)/g, (_match, power: string) => superscript(power));
  out = out.replace(/√\(([A-Za-z0-9.]+)\)/g, "√$1").replace(/\*(?=[A-Za-z(√π])/g, "").replace(/\*/g, "·");
  return out;
}

/** The figure's alt text: a staged drawing names its stage so three frames of one scene read apart, and a graph
 * names the function it draws (R13). */
export function diagramAlt(diagram: Diagram): string {
  if (diagram.kind === "scene") {
    const base = diagram.caption.trim() || "해설 그림";
    const stage = diagram.stages[diagram.frame]?.caption?.trim() || (diagram.frame > 0 ? `${diagram.frame}단계 그림` : "");
    return stage && stage !== base ? `${base}, ${stage}` : base;
  }
  if (diagram.kind === "source") return "문제의 그림";
  return diagram.functions.map((plot) => `${readableFormula(plot.label || plot.expr)}의 그래프`).join(", ");
}

export type LayoutItem =
  | { type: "concept"; id?: string; body: string }
  | { type: "step"; id?: string; stepNumber: number; heading?: string; body: string; latex?: string | null }
  | { type: "mistake"; id?: string; category?: string | null; body: string; latex?: string | null }
  | { type: "check"; id?: string; body: string }
  | { type: "answer"; id?: string; text: string }
  | { type: "note"; id?: string; heading: string; body: string }
  | { type: "alternative"; id?: string; body: string }
  | { type: "figure"; id?: string; diagram: Diagram; caption: string };

export const VERIFIED_NOTE = "단계 수식과 정답을 자동으로 검산했습니다.";
export const VERIFIED_META = " · 답과 단계 수식 자동 검산";

export function layoutProblem(solution: Solution, edition: Edition): LayoutItem[] {
  const blocks = editionBlocks(solutionDocument(solution), edition);
  const stepIds = new Set(blocks.filter((b) => b.kind === "step" && b.id).map((b) => b.id as string));
  const stepBlocks = blocks.filter((b) => b.kind === "step");
  const lastStepId = stepBlocks.length > 0 ? (stepBlocks[stepBlocks.length - 1].id ?? null) : null;

  const byStep = new Map<string, DocBlock[]>();
  const figuresByStep = new Map<string, LayoutItem[]>();
  for (const block of blocks) {
    if (block.kind === "mistake") {
      const target = block.stepRef && stepIds.has(block.stepRef) ? block.stepRef : (lastStepId ?? "");
      const list = byStep.get(target) ?? [];
      list.push(block);
      byStep.set(target, list);
    } else if (block.kind === "figure" && block.diagram && block.stepRef && stepIds.has(block.stepRef)) {
      // A stage of an evolving figure follows the step that draws it.
      const list = figuresByStep.get(block.stepRef) ?? [];
      list.push({ type: "figure", id: block.id ?? undefined, diagram: block.diagram, caption: diagramCaption(block.diagram) });
      figuresByStep.set(block.stepRef, list);
    }
  }

  // Notes copied from checks (same id) are verification internals; documents show one summary line instead.
  const checkIds = new Set(solution.checks.flatMap((c) => (c.id ? [c.id] : [])));
  const items: LayoutItem[] = [];
  let answerBlock: DocBlock | null = null;
  const checks: LayoutItem[] = [];
  const notes: LayoutItem[] = [];
  const alternatives: LayoutItem[] = [];
  let stepIndex = 0;

  for (const block of blocks) {
    switch (block.kind) {
      case "concept":
        items.push({ type: "concept", id: block.id ?? undefined, body: block.body });
        break;
      case "step": {
        stepIndex += 1;
        items.push({
          type: "step",
          id: block.id ?? undefined,
          stepNumber: stepIndex,
          heading: block.heading ?? undefined,
          body: block.body,
          latex: block.latex ?? null,
        });
        items.push(...(figuresByStep.get(block.id ?? "") ?? []));
        figuresByStep.delete(block.id ?? "");
        const mistakes = byStep.get(block.id ?? "") ?? [];
        byStep.delete(block.id ?? "");
        for (const m of mistakes) {
          items.push({
            type: "mistake",
            id: m.id ?? undefined,
            category: m.category ?? null,
            body: m.body,
            latex: m.latex ?? null,
          });
        }
        break;
      }
      case "check":
        checks.push({ type: "check", id: block.id ?? undefined, body: block.body });
        break;
      case "answer":
        answerBlock = block;
        break;
      case "teacher_note": {
        if (block.id && checkIds.has(block.id)) break;
        const heading = block.heading || "교사용";
        notes.push({
          type: "note",
          id: block.id ?? undefined,
          heading: `교사용 · ${heading}`,
          body: block.body,
        });
        break;
      }
      case "alternative":
        alternatives.push({ type: "alternative", id: block.id ?? undefined, body: block.body });
        break;
      case "figure":
        // A stage of a surviving step was placed after that step in the first pass. A stage whose step was folded out
        // of the document still stands where that step would have been; the HTML print fallback draws figures too
        // (src/DocBlocks.tsx), like the PDF.
        if (block.stepRef && stepIds.has(block.stepRef)) break;
        if (block.diagram) {
          items.push({ type: "figure", id: block.id ?? undefined, diagram: block.diagram, caption: diagramCaption(block.diagram) });
        }
        break;
      case "mistake":
        break;
    }
  }

  for (const leftover of figuresByStep.values()) items.push(...leftover);

  for (const leftovers of byStep.values()) {
    for (const m of leftovers) {
      items.push({
        type: "mistake",
        id: m.id ?? undefined,
        category: m.category ?? null,
        body: m.body,
        latex: m.latex ?? null,
      });
    }
  }

  items.push(...checks);

  const answerText = answerBlock?.body.trim() ? answerBlock.body : solution.finalAnswer;
  items.push({ type: "answer", id: answerBlock?.id ?? undefined, text: answerText });
  items.push(...alternatives); // 다른 풀이 follows the answer, as in the server PDF

  if (edition === "teacher") {
    if (solution.acknowledgedChecks && solution.acknowledgedChecks.length > 0) {
      notes.unshift({
        type: "note",
        heading: "교사용 · 검산",
        body: `자동 검산 경고 ${solution.acknowledgedChecks.length}건을 확인하고 승인했습니다.`,
      });
    }
    items.push(...notes);
  }

  return items;
}

