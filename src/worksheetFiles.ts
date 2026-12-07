import { MAX_UPLOAD_BYTES, downloadExport, worksheetMarkdown } from "./client";
import type { ExportFormat, Worksheet } from "./client";
import type { Edition } from "./doc-blocks";

/* Files going into a worksheet (the uploaded problem sheet) and coming out of it (the exported document). */

const EXPORT_NAMES: Record<"markdown" | ExportFormat, string> = { markdown: "Markdown", pdf: "PDF", docx: "Word", hwpx: "한글" };

/** Why a file cannot be sent, checked before any request: the server closes the connection on an oversized
 * body, which would reach the page as a bare network error. */
export function fileProblem(file: File): string | null {
  return file.size > MAX_UPLOAD_BYTES ? "파일은 20MB 이하만 올릴 수 있어요. 쪽을 나누어 올려 주세요."
    : file.size === 0 ? "빈 파일이에요. 내용이 있는 파일을 올려 주세요." : null;
}

/** Downloads the saved worksheet in the chosen format and returns the toast that confirms it. */
export async function downloadWorksheet(saved: Worksheet, format: "markdown" | ExportFormat, edition: Edition): Promise<string> {
  if (format !== "markdown") {
    await downloadExport(saved, format, edition);
    return `${EXPORT_NAMES[format]} 파일을 내려받았어요.`;
  }
  const url = URL.createObjectURL(new Blob([worksheetMarkdown(saved)], { type: "text/markdown;charset=utf-8" }));
  const link = document.createElement("a"); link.href = url; link.download = `${saved.title.replace(/[\\/:*?"<>|]/g, "_")}.md`; link.click();
  URL.revokeObjectURL(url);
  return `${EXPORT_NAMES.markdown} 파일을 내려받았어요.`;
}
