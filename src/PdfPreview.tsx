import { useEffect, useRef, useState } from "react";
import { Download, ExternalLink } from "lucide-react";
import type { Edition } from "./doc-blocks";
import { type Worksheet, canExport, exportNote, previewPdf } from "./client";
import { Segmented } from "./controls";
import { Button, Notice } from "./ui";
import { isIOS } from "./platform";
import "./styles/pdf.css";

/** The server PDF in a frame, with the preview toolbar that owns the 판본 choice (5.16, 6.7). */
export function PdfPreview({ worksheet, edition, onEditionChange, onExport }: {
  readonly worksheet: Worksheet;
  readonly edition: Edition;
  readonly onEditionChange: (edition: Edition) => void;
  readonly onExport: () => void;
}) {
  const [url, setUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const urlRef = useRef<string | null>(null);
  // The browser's PDF viewer draws a white frame for a few seconds after the file arrives (QA 2026-11-08): the
  // loading sheet stays up until the frame reports it has loaded, or a few seconds at most.
  const [frameReady, setFrameReady] = useState(false);
  useEffect(() => {
    setFrameReady(false);
    if (!url) return;
    const fallback = setTimeout(() => setFrameReady(true), 4000);
    return () => clearTimeout(fallback);
  }, [url]);
  // Decided once: iOS Safari shows one page of a framed PDF, so there the sheet opens in a tab of its own (U7).
  const [framed] = useState(() => !isIOS());

  // biome-ignore lint/correctness/useExhaustiveDependencies: `attempt` is the retry counter; changing it asks again.
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    const timer = setTimeout(() => {
      previewPdf(worksheet, edition, controller.signal)
        .then((blob) => {
          if (controller.signal.aborted) return;
          const nextUrl = URL.createObjectURL(blob);
          if (urlRef.current) URL.revokeObjectURL(urlRef.current);
          urlRef.current = nextUrl;
          setUrl(nextUrl);
        })
        .catch((cause: unknown) => {
          if (controller.signal.aborted || (cause instanceof Error && cause.name === "AbortError")) return;
          setError(cause instanceof Error ? cause.message : "미리보기를 만들지 못했어요.");
        })
        .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    }, 600);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [worksheet, edition, attempt]);

  useEffect(() => () => { if (urlRef.current) URL.revokeObjectURL(urlRef.current); }, []);

  // The button follows the export rule of the menu and the server (5.17): off with no approved problem, and the line
  // under the toolbar says why, or how many problems the file prints without an explanation (QA 2026-11-08).
  const exportable = canExport(worksheet);
  const busy = loading || (framed && url !== null && !error && !frameReady);
  const note = exportNote(worksheet);

  return <div className="pdf-preview">
    <div className="pdf-toolbar">
      {/* Stays enabled while the sheet reloads: a disabled radio group drops the keyboard user's focus and ignores
          the arrow keys; a new choice simply cancels the request in flight (QA D). */}
      <Segmented label="판본" value={edition}
        options={[{ value: "teacher", label: "교사용" }, { value: "student", label: "학생용" }]} onChange={onEditionChange} />
      <span className="pdf-meta">{`${worksheet.problems.length}문항`}</span>
      <div className="cluster">
        {url ? <Button aria-label="새 탭에서 열기" title="새 탭에서 열기" onClick={() => window.open(url, "_blank", "noopener")}>
          <ExternalLink size={20} strokeWidth={1.75} aria-hidden /><span className="pdf-open-label">새 탭에서 열기</span></Button> : null}
        <Button variant="primary" onClick={onExport} disabled={!exportable} aria-busy={loading || undefined}
          aria-label="PDF로 내보내기" aria-describedby={note ? "pdf-export-note" : undefined}>
          <Download size={20} strokeWidth={1.75} aria-hidden />
          <span className="wide-only">PDF로 내보내기</span><span className="compact-only">PDF</span></Button>
      </div>
    </div>
    {/* One string, so the count never splits from 문항 ("4 문항") when the text is read or copied; shown on every
        screen, unlike the toolbar count. */}
    {note ? <p className="pdf-export-note" id="pdf-export-note">{note}</p> : null}
    {error ? <Notice kind="error" title="미리보기를 만들지 못했어요">
      <div className="notice-row"><span>{error}</span>
        <Button variant="quiet" onClick={() => setAttempt((value) => value + 1)}>다시 시도</Button></div>
    </Notice> : null}
    <div className={`pdf-frame-wrap${framed ? "" : " unframed"}`} aria-busy={busy || undefined}>
      {busy ? <div className="pdf-loading" role="status">
        <div className="pdf-loading-sheet" aria-hidden="true">
          <span className="boot-block" /><span className="boot-block" /><span className="boot-block" />
        </div>
        <p className="muted">미리보기를 만들고 있어요…</p></div> : null}
      {url && !loading && framed ? <iframe className={`pdf-preview-frame${frameReady ? "" : " pdf-frame-pending"}`}
        title="해설지 PDF 미리보기" onLoad={() => setFrameReady(true)}
        src={`${url}#navpanes=0&toolbar=0&view=FitH`} /> : null}
      {url && !loading && !framed ? <div className="pdf-open-only">
        <p className="muted">iPhone·iPad에서는 미리보기 창에 첫 쪽만 보여요. 새 탭에서 해설지 전체를 볼 수 있어요.</p>
        <a className="button primary" href={url} target="_blank" rel="noopener noreferrer">
          <ExternalLink size={20} strokeWidth={1.75} aria-hidden />새 탭에서 PDF 열기</a>
      </div> : null}
    </div>
  </div>;
}
