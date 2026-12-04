import { useRef, useState } from "react";
import { FileUp, LoaderCircle } from "lucide-react";
import { Button } from "./ui";

/** What the file picker offers; the server tells the formats apart by content (src: server/uploads.py). */
export const UPLOAD_ACCEPT = ".pdf,.hwp,.hwpx,.doc,.docx,.png,.jpg,.jpeg,.heic,.heif,.txt,.md";

/** The quiet ways to start without a file; nothing when the page offers neither. */
function UploadAlternatives({ disabled, onManual, onSample }: { readonly disabled: boolean; readonly onManual?: () => void; readonly onSample?: () => void }) {
  if (!onManual && !onSample) return null;
  return <div className="upload-alternatives">
    {onManual ? <Button variant="quiet" disabled={disabled} onClick={onManual}>문제를 직접 입력할게요</Button> : null}
    {onSample ? <Button variant="quiet" disabled={disabled} onClick={onSample}>예제 문제지로 해 볼게요</Button> : null}
  </div>;
}

/** The drop zone for a worksheet file (5.13): one primary to pick a file, drag and drop, and typing problems in by
 * hand as the quiet alternative. While a file is being read the well says so in place. */
export function UploadWell({ title, hint, busy, disabled, onFile, onManual, onSample, className = "", heading: Heading = "h2" }: {
  readonly title: string;
  /** h3 when the well sits under a section heading of its own (the first-run page). */
  readonly heading?: "h2" | "h3";
  readonly hint: string;
  readonly busy: boolean;
  readonly disabled: boolean;
  readonly onFile: (file: File) => void;
  readonly onManual?: () => void;
  /** Starts from the built-in sample worksheet, for trying the app without a file at hand. */
  readonly onSample?: () => void;
  readonly className?: string;
}) {
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const take = (file: File | undefined) => { if (file && !disabled) onFile(file); };
  return <section className={`upload-well${dragging ? " dragging" : ""} ${className}`} aria-label="문제지 올리기" aria-busy={busy || undefined}
    onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
    onDragLeave={() => setDragging(false)}
    onDrop={(event) => { event.preventDefault(); setDragging(false); take(event.dataTransfer.files?.[0]); }}>
    <input ref={input} hidden type="file" accept={UPLOAD_ACCEPT} onChange={(event) => {
      take(event.target.files?.[0]); event.target.value = "";
    }} />
    {busy ? <LoaderCircle size={32} strokeWidth={1.5} aria-hidden className="upload-icon spin" /> : <FileUp size={32} strokeWidth={1.5} aria-hidden className="upload-icon" />}
    <Heading tabIndex={-1}>{busy ? "문제지를 나누고 있어요" : title}</Heading>
    <p>{busy ? "글자 PDF와 텍스트는 바로, 사진·한글·Word 파일은 쪽 단위로 준비해요." : hint}</p>
    {busy ? null : <>
      <Button variant="primary" disabled={disabled} onClick={() => input.current?.click()}><FileUp size={20} strokeWidth={1.75} aria-hidden />파일 선택</Button>
      <p className="upload-hint">PDF, 한글, Word, 사진, TXT 파일을 여기에 끌어다 놓아도 돼요</p>
      <UploadAlternatives disabled={disabled} onManual={onManual} onSample={onSample} />
    </>}
  </section>;
}
