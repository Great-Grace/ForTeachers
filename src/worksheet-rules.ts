import { isValidMath } from "./math";
import type { Problem, Solution, Worksheet } from "./harness-contracts";
import { withoutCheckNotes } from "./doc-blocks";

/* What a problem and its explanation may do on the screen, as the server rules on save and export; each rule here
   repeats one there so the screen never offers what the server would refuse. */

export function solutionContractStatus(solution: Solution): "legacy_unverified" | "versioned" {
  return solution.artifact ? "versioned" : "legacy_unverified";
}

export function newProblem(index: number, page = 1): Problem {
  return { id: crypto.randomUUID(), number: String(index + 1), text: "", memo: "", depth: "auto", page, confirmed: false, solution: null, needsFigure: false, figureNote: "", figureFacts: [], figureFactsConfirmed: false, figureCaptions: {}, figureLayout: {}, readIssues: [] };
}

/** How the screen names a problem: "24번", or "미적분 24번" when the source names its elective section, since a 수능
 * paper numbers each elective 23-30 again (server/reasons.py problem_label follows the same rule). */
export function problemLabel(problem: Pick<Problem, "number" | "subject">): string {
  const subject = problem.subject?.trim();
  return subject ? `${subject} ${problem.number}번` : `${problem.number}번`;
}

/** The number for a problem the teacher adds: one past the largest number in use, so an added problem never
 * repeats a number that is still there (UC-C04). */
export function nextProblemNumber(problems: readonly Pick<Problem, "number">[]): string {
  const used = problems.map((problem) => Number.parseInt(problem.number, 10)).filter(Number.isFinite);
  return String(used.length ? Math.max(...used) + 1 : problems.length + 1);
}

/** Moving or deleting a problem keeps the sheet's numbering in order (UC-C04, UC-C05): when the numbers ran up one
 * by one before (1-4, or 13-20 of an exam), the problems after the change are numbered from the same start by
 * position. Numbers that did not run in order (가, 나, or a gap the teacher made) stay with their problems. */
export function keepNumberRun<T extends Pick<Problem, "number">>(before: readonly T[], after: readonly T[]): T[] {
  const values = before.map((problem) => (/^\d+$/.test(problem.number) ? Number(problem.number) : Number.NaN));
  const run = values.length > 0 && values.every((value, at) => Number.isFinite(value) && (at === 0 || value === values[at - 1] + 1));
  if (!run) return [...after];
  return after.map((problem, at) => {
    const number = String(values[0] + at);
    return problem.number === number ? problem : { ...problem, number };
  });
}

/** The circled choice marks (①-⑩) with nothing after them in a problem's text, in order: "① 2 ② ③ 4" gives ["②"].
 * An empty choice would print as a bare mark, so the confirm screen names it. */
export function emptyChoices(text: string): string[] {
  return [...text.matchAll(/([①-⑩])[ \t\u3000]*(?=[①-⑩]|\n|$)/g)].map((match) => match[1]);
}

/** The fields a draft is made from. Whether the problem needs its figure is part of them (its facts and image), as on
 * the server (generation_input): '그림 없이 풀 수 있어요' drops a draft made from the figure (review S1). */
const DRAFT_INPUTS = ["text", "memo", "depth", "needsFigure"] as const;
const DRAFT_INPUTS_BY_VALUE = ["figureFacts", "blocks", "graphChoice"] as const;

function invalidatesDraft(problem: Problem, patch: Partial<Problem>): boolean {
  return DRAFT_INPUTS.some((key) => patch[key] !== undefined && patch[key] !== problem[key])
    || DRAFT_INPUTS_BY_VALUE.some((key) => patch[key] !== undefined && JSON.stringify(patch[key]) !== JSON.stringify(problem[key]));
}

/** The unconfirmed-figure mark follows the problem, and an approval whose figure facts lose their confirmation goes
 * back to draft, as the server does on save (figure_marked), so unticking the confirmation never fails the save. */
function withFigureMark(next: Problem): Problem {
  const solution = next.solution;
  const mark = figureFactsUnconfirmed(next);
  if (!solution || (mark === Boolean(solution.unconfirmedFigureFacts) && !(mark && solution.status === "approved"))) return next;
  return { ...next, solution: { ...solution, unconfirmedFigureFacts: mark, status: mark ? "draft" : solution.status } };
}

export function changeProblem(problem: Problem, patch: Partial<Problem>): Problem {
  const invalidates = invalidatesDraft(problem, patch);
  // A reading the teacher has changed is no longer the reading the server checked; the next save checks it again.
  const reread = patch.text !== undefined && patch.text !== problem.text;
  return withFigureMark({ ...problem, ...patch, readIssues: reread ? [] : (patch.readIssues ?? problem.readIssues),
    solution: invalidates ? null : (patch.solution === undefined ? problem.solution : patch.solution) });
}

export function changeSolution(solution: Solution, patch: Partial<Solution>): Solution {
  return {
    ...solution,
    ...patch,
    document: patch.document ?? withoutCheckNotes(solution.document, solution.checks),
    status: "draft",
    acknowledgedChecks: [],
    checks: [
      { id: crypto.randomUUID(), status: "warning", message: "수정한 해설이에요. 정답과 조건을 다시 확인한 뒤 승인해 주세요." },
    ],
  };
}

export type Check = Solution["checks"][number];

export function unacknowledgedFailures(solution: Solution): Check[] {
  const acknowledged = new Set(solution.acknowledgedChecks);
  return solution.checks.filter(
    (check) => check.status === "fail" && (!check.id || !acknowledged.has(check.id)),
  );
}

/** A step is prose, a formula line, or both (a line of working needs no sentence); its formula must parse. */
export function stepComplete(step: Solution["steps"][number]): boolean {
  return (step.body.trim().length > 0 || (step.latex ?? "").trim().length > 0) && isValidMath(step.latex);
}

/** Needs its figure and has facts (or graph-choice shapes) read from it that the teacher has not confirmed: a draft
 * made from them waits for the confirmation before approval and export (the server marks such drafts too). */
export function figureFactsUnconfirmed(problem: Problem): boolean {
  return problem.needsFigure && !problem.figureFactsConfirmed && (problem.figureFacts.length > 0 || Boolean(problem.graphChoice));
}

/** Whether the problem's explanation may go into a file: confirmed, approved, answered, every step complete, no failing
 * check left unacknowledged, figure conditions confirmed and a proof's review done. The server's export repeats it (`printable`). */
export function printable(problem: Problem): boolean {
  return problem.confirmed && problem.solution?.status === "approved" && problem.solution.finalAnswer.trim().length > 0
    && problem.solution.steps.length > 0 && problem.solution.steps.every(stepComplete)
    && unacknowledgedFailures(problem.solution).length === 0
    && !problem.solution.unconfirmedFigureFacts && !figureFactsUnconfirmed(problem)
    && (problem.solution.proofReview ?? []).every((item) => item.confirmed)
    && (problem.solution.sourceReview ?? []).every((item) => item.confirmed);
}

/** A file needs one problem whose explanation may print; every other problem prints in its place without one
 * (해설 없음), so one failed problem does not hold back the whole sheet (QA 2026-11-08). */
export function canExport(worksheet: Worksheet): boolean {
  return worksheet.problems.some(printable);
}

/** Every problem's explanation may print: the editing step is done. */
export function allApproved(worksheet: Worksheet): boolean {
  return worksheet.problems.length > 0 && worksheet.problems.every(printable);
}

/** The worksheet as a file shows it: explanations only where they may print. */
export function printedCopy(worksheet: Worksheet): Worksheet {
  return { ...worksheet, problems: worksheet.problems.map((problem) => printable(problem) ? problem : { ...problem, solution: null }) };
}

/** What the export controls say before a file is made: why there is none yet, or how many problems print without an
 * explanation. Null when every problem prints with its own. */
export function exportNote(worksheet: Worksheet): string | null {
  if (!canExport(worksheet)) return "승인한 문항이 없어 아직 내보낼 수 없어요. 해설이 없는 문항은 다시 만들거나 직접 써서 승인하면 내보낼 수 있어요.";
  // A problem left without an explanation (its making failed) and a draft not yet approved are told apart: one number
  // for both sent the teacher looking for approvals that did not exist (QA 2026-11-24)
  const left = worksheet.problems.filter((problem) => !printable(problem));
  const missing = left.filter((problem) => !problem.solution).length;
  const unapproved = left.length - missing;
  if (!left.length) return null;
  if (!missing) return `아직 승인하지 않은 ${unapproved}문항은 해설 없이 문제만 실려요.`;
  if (!unapproved) return `해설이 없는 ${missing}문항은 문제만 실려요.`;
  return `해설이 없는 ${missing}문항과 아직 승인하지 않은 ${unapproved}문항은 문제만 실려요.`;
}
