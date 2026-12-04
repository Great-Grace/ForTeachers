import type { DocBlock, Problem, Solution, Worksheet } from "./harness-contracts";
import { KIND_LABELS, solutionDocument, withoutCheckNotes } from "./doc-blocks";

export type Change<T> = {
  before: T;
  after: T;
};

export type BlockFieldChange = {
  field: "heading" | "body" | "latex";
  before: string;
  after: string;
};

export type BlockDiff = {
  id: string;
  label: string;
  kind: "added" | "removed" | "changed";
  fields: BlockFieldChange[];
};

export type SolutionDiff = {
  kind: "added" | "removed" | "changed";
  /** The explanation's own title (해설 제목); a title-only edit is still a version difference (R1). */
  title: Change<string> | null;
  status: Change<string> | null;
  finalAnswer: Change<string> | null;
  blocks: BlockDiff[];
};

export type ProblemDiff = {
  id: string;
  number: string;
  /** The elective section, so the diff names "미적분 24번" like the rest of the screen (problemLabel). */
  subject: string | null;
  kind: "added" | "removed" | "changed";
  text: Change<string> | null;
  memo: Change<string> | null;
  solution: SolutionDiff | null;
};

export type WorksheetDiff = {
  title: Change<string> | null;
  frame: Change<string> | null;
  /** Who the explanations were written for; restoring a version brings it back with them. */
  audience: Change<string> | null;
  problems: ProblemDiff[];
};

function blockLabel(block: DocBlock): string {
  const base = KIND_LABELS[block.kind] ?? block.kind;
  if (block.kind === "step" && block.heading && block.heading.trim().length > 0) {
    return `${base}: ${block.heading}`;
  }
  return base;
}

function blockFields(before: DocBlock | null, after: DocBlock | null): BlockFieldChange[] {
  const fields: BlockFieldChange[] = [];
  const beforeHeading = before?.heading ?? "";
  const afterHeading = after?.heading ?? "";
  if (beforeHeading !== afterHeading) {
    fields.push({ field: "heading", before: beforeHeading, after: afterHeading });
  }
  const beforeBody = before?.body ?? "";
  const afterBody = after?.body ?? "";
  if (beforeBody !== afterBody) {
    fields.push({ field: "body", before: beforeBody, after: afterBody });
  }
  const beforeLatex = before?.latex ?? "";
  const afterLatex = after?.latex ?? "";
  if (beforeLatex !== afterLatex) {
    fields.push({ field: "latex", before: beforeLatex, after: afterLatex });
  }
  return fields;
}

function diffBlocks(beforeBlocks: DocBlock[], afterBlocks: DocBlock[]): BlockDiff[] {
  const blockKey = (b: DocBlock, idx: number) => (b.id ? `id:${b.id}` : `idx:${idx}`);
  const beforeMap = new Map<string, { block: DocBlock; index: number }>();
  beforeBlocks.forEach((block, index) => {
    beforeMap.set(blockKey(block, index), { block, index });
  });

  const afterMap = new Map<string, { block: DocBlock; index: number }>();
  afterBlocks.forEach((block, index) => {
    afterMap.set(blockKey(block, index), { block, index });
  });

  const diffs: BlockDiff[] = [];

  afterBlocks.forEach((afterBlock, index) => {
    const key = blockKey(afterBlock, index);
    const existing = beforeMap.get(key);
    if (!existing) {
      diffs.push({
        id: afterBlock.id ?? String(index),
        label: blockLabel(afterBlock),
        kind: "added",
        fields: blockFields(null, afterBlock),
      });
    } else {
      const fields = blockFields(existing.block, afterBlock);
      if (fields.length > 0) {
        diffs.push({
          id: afterBlock.id ?? existing.block.id ?? String(index),
          label: blockLabel(afterBlock),
          kind: "changed",
          fields,
        });
      }
    }
  });

  beforeBlocks.forEach((beforeBlock, index) => {
    const key = blockKey(beforeBlock, index);
    if (!afterMap.has(key)) {
      diffs.push({
        id: beforeBlock.id ?? String(index),
        label: blockLabel(beforeBlock),
        kind: "removed",
        fields: blockFields(beforeBlock, null),
      });
    }
  });

  return diffs;
}

/** The document as the teacher sees it: notes copied from verification checks live in the review panel, so a
 * recheck must not read as a 교사용 메모 addition in the version diff (F2). */
function teacherDocument(solution: Solution): DocBlock[] {
  return withoutCheckNotes(solutionDocument(solution), solution.checks) ?? [];
}

function diffSolution(before: Solution | null, after: Solution | null): SolutionDiff | null {
  if (!before && !after) return null;

  if (!before && after) {
    return {
      kind: "added",
      title: { before: "", after: after.title ?? "" },
      status: { before: "", after: after.status },
      finalAnswer: { before: "", after: after.finalAnswer ?? "" },
      blocks: diffBlocks([], teacherDocument(after)),
    };
  }

  if (before && !after) {
    return {
      kind: "removed",
      title: { before: before.title ?? "", after: "" },
      status: { before: before.status, after: "" },
      finalAnswer: { before: before.finalAnswer ?? "", after: "" },
      blocks: diffBlocks(teacherDocument(before), []),
    };
  }

  if (before && after) {
    const titleChange = (before.title ?? "") !== (after.title ?? "")
      ? { before: before.title ?? "", after: after.title ?? "" }
      : null;
    const statusChange = before.status !== after.status
      ? { before: before.status, after: after.status }
      : null;
    const finalAnswerChange = (before.finalAnswer ?? "") !== (after.finalAnswer ?? "")
      ? { before: before.finalAnswer ?? "", after: after.finalAnswer ?? "" }
      : null;
    const blocks = diffBlocks(teacherDocument(before), teacherDocument(after));

    if (titleChange !== null || statusChange !== null || finalAnswerChange !== null || blocks.length > 0) {
      return {
        kind: "changed",
        title: titleChange,
        status: statusChange,
        finalAnswer: finalAnswerChange,
        blocks,
      };
    }
  }

  return null;
}

export function diffWorksheets(before: Worksheet, after: Worksheet): WorksheetDiff {
  const titleChange = before.title !== after.title
    ? { before: before.title, after: after.title }
    : null;
  const frameChange = before.frame !== after.frame
    ? { before: before.frame, after: after.frame }
    : null;
  const audienceChange = before.audience !== after.audience
    ? { before: before.audience, after: after.audience }
    : null;

  const beforeMap = new Map<string, Problem>();
  for (const p of before.problems) {
    beforeMap.set(p.id, p);
  }

  const afterMap = new Map<string, Problem>();
  for (const p of after.problems) {
    afterMap.set(p.id, p);
  }

  const problemDiffs: ProblemDiff[] = [];

  for (const afterProblem of after.problems) {
    const beforeProblem = beforeMap.get(afterProblem.id);
    if (!beforeProblem) {
      const text = (afterProblem.text ?? "") !== ""
        ? { before: "", after: afterProblem.text }
        : null;
      const memo = (afterProblem.memo ?? "") !== ""
        ? { before: "", after: afterProblem.memo }
        : null;
      problemDiffs.push({
        id: afterProblem.id,
        number: afterProblem.number,
        subject: afterProblem.subject ?? null,
        kind: "added",
        text,
        memo,
        solution: diffSolution(null, afterProblem.solution),
      });
    } else {
      const text = (beforeProblem.text ?? "") !== (afterProblem.text ?? "")
        ? { before: beforeProblem.text ?? "", after: afterProblem.text ?? "" }
        : null;
      const memo = (beforeProblem.memo ?? "") !== (afterProblem.memo ?? "")
        ? { before: beforeProblem.memo ?? "", after: afterProblem.memo ?? "" }
        : null;
      const solution = diffSolution(beforeProblem.solution, afterProblem.solution);

      if (text !== null || memo !== null || solution !== null) {
        problemDiffs.push({
          id: afterProblem.id,
          number: afterProblem.number,
          subject: afterProblem.subject ?? null,
          kind: "changed",
          text,
          memo,
          solution,
        });
      }
    }
  }

  for (const beforeProblem of before.problems) {
    if (!afterMap.has(beforeProblem.id)) {
      const text = (beforeProblem.text ?? "") !== ""
        ? { before: beforeProblem.text, after: "" }
        : null;
      const memo = (beforeProblem.memo ?? "") !== ""
        ? { before: beforeProblem.memo, after: "" }
        : null;
      problemDiffs.push({
        id: beforeProblem.id,
        number: beforeProblem.number,
        subject: beforeProblem.subject ?? null,
        kind: "removed",
        text,
        memo,
        solution: diffSolution(beforeProblem.solution, null),
      });
    }
  }

  return {
    title: titleChange,
    frame: frameChange,
    audience: audienceChange,
    problems: problemDiffs,
  };
}
