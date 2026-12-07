import type { Worksheet } from "./client";
import { Button } from "./ui";
import { AgentNote } from "./AgentStatus";
import { officeKind, sourceUnread } from "./worksheet-stage";

type Wording = { readonly title: string; readonly body: string; readonly button: string };

/** What the card says about reading the pages in `unread` (at least one), by why they must be read from their
 * images: a 한글 or Word file, a text PDF whose formulas are not stored as text (an HWP export; the card says why and
 * what it costs, since the teacher saw a text file, pilot QA 2026-11-08), any other text PDF (its text layer mixes
 * numbers, formulas and answer pages too often to make problems from: server/uploads.py, 내신 QA 2026-11-22), or
 * a scan. */
export function transcribeWording(worksheet: Worksheet, unread: readonly number[]): Wording {
  const office = officeKind(worksheet);
  if (office) return {
    title: `${office} 파일을 읽어 문항으로 나눠요`,
    body: `${office} 파일은 쪽 이미지를 읽어야 문항이 생겨요. 읽은 결과는 원문과 비교해 확인해 주세요.`,
    button: `${office} 파일 읽기`,
  };
  // Some pages of the file already gave problems; only the others wait to be read.
  const partlyUnread = unread.length > 0 && !sourceUnread(worksheet);
  if (worksheet.source?.unreadable === "math") return {
    title: "쪽 이미지를 읽어 문항으로 나눠요",
    body: `이 PDF는 수식이 글자로 저장되지 않아 글자만 꺼내면 분수와 첨자가 깨져요. ${partlyUnread ? `${unread.join("·")}쪽은` : `${unread.length}쪽을`} 이미지로 읽어야 문항이 생기고, 쪽을 하나씩 읽어서 몇 분 걸릴 수 있어요.${partlyUnread ? " 다른 쪽의 문항은 그대로 두어요." : ""}`,
    button: "쪽 이미지 읽기",
  };
  if (worksheet.source?.unreadable === "layer") return {
    title: "쪽 이미지를 읽어 문항으로 나눠요",
    body: `PDF에서 꺼낸 글자는 수식·문항 번호·정답 쪽이 섞이기 쉬워서, 쪽 이미지를 읽어 문항을 만들어요. ${unread.length}쪽을 읽어야 문항이 생기고, 몇 분 걸릴 수 있어요. 정답·해설 쪽은 문항으로 넣지 않아요.`,
    button: "쪽 이미지 읽기",
  };
  return {
    title: "스캔한 쪽을 읽어 문항으로 나눠요",
    body: partlyUnread
      ? `${unread.join("·")}쪽은 글자를 꺼낼 수 없어 쪽 이미지를 읽어야 문항이 생겨요. 다른 쪽의 문항은 그대로 두어요.`
      : "사진·스캔 PDF나 글자를 꺼낼 수 없는 PDF는 쪽 이미지를 읽어야 문항이 생겨요. 읽은 결과는 원문과 비교해 확인해 주세요.",
    button: "스캔한 쪽 읽기",
  };
}

/** The card that offers to read the pages still waiting. */
export function TranscribeAction({ worksheet, unread, locked, onTranscribe }: {
  readonly worksheet: Worksheet;
  readonly unread: readonly number[];
  readonly locked: boolean;
  readonly onTranscribe: () => void;
}) {
  const wording = transcribeWording(worksheet, unread);
  return <div className="transcribe-action">
    <div><strong>{wording.title}</strong>
      <p className="muted">{wording.body}</p></div>
    <Button variant="primary" disabled={locked} onClick={onTranscribe}>{wording.button}</Button>
    <AgentNote />
  </div>;
}
