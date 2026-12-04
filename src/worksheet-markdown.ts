import type { DocBlock, Problem, Solution, Worksheet } from "./harness-contracts";
import { CATEGORY_LABELS, KIND_LABELS, editionBlocks, solutionDocument } from "./doc-blocks";
import type { Edition } from "./doc-blocks";
import { printable, problemLabel } from "./worksheet-rules";

/** The problem's data tables as Markdown tables, header row first (F6). */
function tableMarkdown(problem: Problem): string[] {
  const cell = (text: string) => text.replaceAll("|", "\\|") || " ";
  return (problem.blocks ?? []).flatMap((block) => block.kind !== "table" ? [] : [
    `| ${block.rows[0].map(cell).join(" | ")} |`, `|${block.rows[0].map(() => " --- ").join("|")}|`,
    ...block.rows.slice(1).map((row) => `| ${row.map(cell).join(" | ")} |`), "",
  ]);
}

function blockMarkdown(block: DocBlock): string[] {
  if (block.kind === "step") {
    const lines = [`#### ${block.heading ?? ""}`, block.body];
    if (block.latex) {
      lines.push(`$$\n${block.latex}\n$$`);
    }
    lines.push("");
    return lines;
  }
  if (block.kind === "mistake") {
    const categoryLabel = block.category ? CATEGORY_LABELS[block.category] : "";
    const wrongMath = block.latex ? ` (틀린 예: $${block.latex}$)` : "";
    return [`- **${categoryLabel}** ${block.body}${wrongMath}`, ""];
  }
  const kindLabel = KIND_LABELS[block.kind];
  return [`**${kindLabel}** ${block.body}`, ""];
}

/** The teacher's copy says which failing checks were acknowledged before approval. */
function acknowledgedLines(solution: Solution, edition: Edition): string[] {
  if (edition !== "teacher" || solution.acknowledgedChecks.length === 0) return [];
  const ackMessages = solution.checks
    .filter((c) => c.id && solution.acknowledgedChecks.includes(c.id))
    .map((c) => c.message)
    .join("; ");
  return [`> 검산 경고 ${solution.acknowledgedChecks.length}건을 교사가 확인하고 승인했습니다: ${ackMessages}`, ""];
}

export function worksheetMarkdown(worksheet: Worksheet, edition: Edition = "teacher"): string {
  return [
    `# ${worksheet.title}`, "",
    ...worksheet.problems.flatMap((problem) => {
      // Only an approved explanation goes into a file; the problem keeps its place without one (해설 없음).
      if (!problem.solution || !printable(problem)) return [`## ${problemLabel(problem)} · 해설 없음`, problem.text, "", ...tableMarkdown(problem)];
      return [
        `## ${problemLabel(problem)}`,
        ...acknowledgedLines(problem.solution, edition),
        problem.text, "", ...tableMarkdown(problem), `### ${problem.solution.title}`, "",
        ...editionBlocks(solutionDocument(problem.solution), edition).flatMap(blockMarkdown),
      ];
    }),
  ].join("\n");
}
