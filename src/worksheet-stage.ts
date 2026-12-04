import type { RefObject } from "react";
import type { BlockProposal, Job, Problem, Session, Worksheet } from "./harness-contracts";
import type { Edition } from "./doc-blocks";

/* What the three stages of a worksheet share: the stage names, the props every stage view picks from, and the
   checks on a worksheet that more than one stage asks. Stage views and the workspace hooks import from here, so
   none of them needs another's module for a type. */

export type Stage = "problems" | "frame" | "document";

export type ViewProps = {
  readonly stage: Stage;
  readonly worksheet: Worksheet;
  readonly savedWorksheet: Worksheet | null;
  readonly selected: Problem | null;
  readonly locked: boolean;
  /** The running action's label, so the upload well can say a file is being read. */
  readonly busy?: string | null;
  /** Reviewing, editing and saving drafts: open while the remaining problems are being made. */
  readonly editLocked: boolean;
  readonly generating: boolean;
  readonly missed: Record<string, Job["missed"][number]>;
  readonly dirty: boolean;
  readonly grid: boolean;
  readonly preview: boolean;
  readonly edition: Edition;
  readonly capabilities: Session["capabilities"];
  readonly fileInput: RefObject<HTMLInputElement>;
  readonly onSelect: (id: string | null) => void;
  readonly onGrid: (value: boolean) => void;
  readonly onPreview: (value: boolean) => void;
  readonly onEditionChange: (edition: Edition) => void;
  readonly onStage: (value: Stage) => void;
  readonly onChange: (worksheet: Worksheet) => void;
  readonly onProblemChange: (problem: Problem) => void;
  readonly onMove: (direction: -1 | 1) => void;
  readonly onUpload: (file: File) => void;
  readonly onGenerate: () => void;
  readonly onTranscribe: () => void;
  readonly onExport: (format: "markdown" | "pdf" | "docx" | "hwpx") => void;
  readonly history: boolean;
  readonly onHistory: (open: boolean) => void;
  readonly onRestore: (fromRevision: number) => void;
  readonly onRequestRevision: (problemId: string, blockId: string, instruction: string) => Promise<BlockProposal>;
  /** The app's one toast (5.11), for outcomes a stage cannot show in place. */
  readonly onToast?: (message: string) => void;
};

/** The busy label while a file is being read, which the upload well shows in place. */
export const UPLOAD_LABEL = "문제지 확인 중";

/** A scan nothing has been read from yet: its page placeholders are empty and no band came from a text layer. */
export function sourceUnread(worksheet: Worksheet) {
  return worksheet.source !== null && worksheet.source.kind !== "text"
    && !worksheet.problems.some((item) => item.text.trim() || item.crop);
}

/** Pages still waiting to be read from their image: every problem on them is an empty, unconfirmed placeholder
 * with no band. A whole scan, or a scanned page inside a printed PDF; the transcribe job reads these pages. */
export function unreadPages(worksheet: Worksheet): number[] {
  if (worksheet.source === null || worksheet.source.kind === "text") return [];
  const waiting = new Map<number, boolean>();
  for (const item of worksheet.problems) {
    waiting.set(item.page, (waiting.get(item.page) ?? true) && !item.text.trim() && !item.crop && !item.confirmed);
  }
  return [...waiting].filter(([, unread]) => unread).map(([page]) => page).sort((a, b) => a - b);
}

/** Page numbers as a short range: "21~40" for a run, "3·7" otherwise. */
export function pageRange(pages: readonly number[]): string {
  if (!pages.length) return "";
  const run = pages.every((page, index) => index === 0 || page === pages[index - 1] + 1);
  return run && pages.length > 1 ? `${pages[0]}~${pages[pages.length - 1]}` : pages.join("·");
}

/** An empty problem the teacher must fill or delete, as opposed to a placeholder for a page waiting to be read. */
export function emptyNeedsText(worksheet: Worksheet) {
  const unread = unreadPages(worksheet);
  return worksheet.problems.some((item) => !item.text.trim() && !unread.includes(item.page));
}

/** 한글 or Word when the source was such a file: the server keeps the PDF it drew, under the original name. */
export function officeKind(worksheet: Worksheet): "한글" | "Word" | null {
  const name = worksheet.source?.name ?? "";
  return /\.hwpx?$/i.test(name) ? "한글" : /\.docx?$/i.test(name) ? "Word" : null;
}
