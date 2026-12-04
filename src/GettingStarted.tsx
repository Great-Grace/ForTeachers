import { SlidersHorizontal } from "lucide-react";
import { Button } from "./ui";
import { RichText } from "./DocBlocks";
import { UploadWell } from "./UploadWell";
import { SAMPLE_WORKSHEET } from "./sample";
import "./styles/onboarding.css";

/* First run (DESIGN.md 6.2): a teacher with no worksheet yet sees the two ways in side by side, their own file or
   the built-in sample, the four steps the worksheet will go through, and where to tell the app their own way of
   teaching. Every start button sits in the first screen on a phone (UC-A06). */

const STEPS = [
  { title: "문항 확인", body: "나눈 문항이 문제지와 같은지 보고 확인해요." },
  { title: "학년과 양식", body: "가르치는 반의 학년과 설명 구조를 골라요." },
  { title: "검토와 승인", body: "검산을 통과한 해설을 읽고, 고친 뒤 승인해요." },
  { title: "내려받기", body: "승인한 문항을 PDF, 한글, Word로 받아요." },
];

/** The sample's problems as one line each, for the card that offers it ("1. ..." numbering dropped). */
const SAMPLE_PROBLEMS = SAMPLE_WORKSHEET.text.split("\n").map((line) => line.replace(/^\d+\.\s*/, "").trim()).filter(Boolean);

export function GettingStarted({ busy, disabled, onFile, onManual, onSample, onStyle }: {
  readonly busy: boolean;
  readonly disabled: boolean;
  readonly onFile: (file: File) => void;
  readonly onManual: () => void;
  readonly onSample: () => void;
  readonly onStyle: () => void;
}) {
  return <section className="getting-started" aria-labelledby="start-title">
    <div className="start-head">
      <h2 id="start-title" tabIndex={-1}>첫 해설지를 만들어 볼까요?</h2>
      <p>문제지를 올리면 네 단계를 거쳐 해설지가 나와요. 파일이 없다면 예제 문제지로 끝까지 해 볼 수 있어요.</p>
    </div>
    <div className="start-options">
      <UploadWell className="start-option" heading="h3" title="내 문제지로 시작" hint="PDF, 한글, Word, 사진, 텍스트 파일을 올리면 문항을 나눠 드려요."
        busy={busy} disabled={disabled} onFile={onFile} onManual={onManual} />
      <section className="start-option start-sample" aria-labelledby="start-sample-title">
        <h3 id="start-sample-title">예제 문제지로 먼저 해 보기</h3>
        <p>직접 쓴 중학교 문항 {SAMPLE_PROBLEMS.length}개로 문항 확인부터 내려받기까지 해 봐요.</p>
        <ol className="start-sample-list">{SAMPLE_PROBLEMS.map((text) => <li key={text}><RichText text={text} /></li>)}</ol>
        <Button disabled={disabled || busy} onClick={onSample}>예제 문제지로 해 볼게요</Button>
      </section>
    </div>
    <ol className="start-steps" aria-label="해설지를 만드는 순서">
      {STEPS.map((step, index) => <li key={step.title}>
        <span className="start-step-number" aria-hidden="true">{index + 1}</span>
        <div><strong>{step.title}</strong><p>{step.body}</p></div>
      </li>)}
    </ol>
    <section className="start-style" aria-labelledby="start-style-title">
      <SlidersHorizontal size={20} strokeWidth={1.75} aria-hidden className="start-style-icon" />
      <div><h3 id="start-style-title">해설에 내 방식을 담으려면</h3>
        <p>즐겨 쓰는 풀이 방법과 강조할 점을 먼저 알려 두면, 그 방식으로 해설을 써요. 나중에 정해도 돼요.</p></div>
      <Button variant="quiet" onClick={onStyle}>내 해설 스타일 열기</Button>
    </section>
  </section>;
}
