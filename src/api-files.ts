import type { Worksheet } from "./harness-contracts";
import type { Edition } from "./doc-blocks";
import { fetchFile } from "./api-transport";

/* Answers that are files: the exports, the data ZIP and the preview PDF. */

export type ExportFormat = "pdf" | "docx" | "hwpx";

/** Hands a response's bytes to the browser's download machinery under the given file name. */
function saveBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url; link.download = name; link.click();
  URL.revokeObjectURL(url);
}

function downloadName(result: Response, fallback: string): string {
  const encoded = /filename\*=UTF-8''([^;]+)/.exec(result.headers.get("Content-Disposition") ?? "")?.[1];
  return encoded ? decodeURIComponent(encoded) : fallback;
}

/** Server-rendered document (Typst PDF or Word); the filename comes from the server's Content-Disposition. */
export async function downloadExport(worksheet: Worksheet, format: ExportFormat, edition: Edition): Promise<void> {
  const path = `/api/worksheets/${encodeURIComponent(worksheet.id)}/export.${format}?edition=${edition}`;
  const result = await fetchFile(path, {}, "파일을 만들지 못했어요.");
  saveBlob(await result.blob(), downloadName(result, `${worksheet.title}.${format}`));
}

const accountExportUrl = "/api/account/export";

/** The data ZIP is built per request, so the page waits for the bytes before it says the file is in hand. */
export async function downloadAccountData(): Promise<void> {
  const result = await fetchFile(accountExportUrl, {}, "내 데이터를 만들지 못했어요.");
  saveBlob(await result.blob(), downloadName(result, "forteachers-data.zip"));
}

export async function previewPdf(worksheet: Worksheet, edition: Edition, signal?: AbortSignal): Promise<Blob> {
  const path = `/api/worksheets/${encodeURIComponent(worksheet.id)}/preview.pdf?edition=${edition}`;
  const result = await fetchFile(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      title: worksheet.title,
      frame: worksheet.frame,
      problems: worksheet.problems,
    }),
    signal,
  }, "미리보기를 만들지 못했어요.");
  return await result.blob();
}
