import { useState } from "react";
import { Lightbulb } from "lucide-react";
import { allApproved, canExport } from "./worksheet-rules";
import type { Worksheet } from "./client";
import { sourceUnread } from "./worksheet-stage";
import type { Stage } from "./worksheet-stage";
import { Button } from "./ui";
import "./styles/onboarding.css";

/* The next thing to do on this step, in one line, until the teacher has taken one worksheet all the way to a file
   or turns the guide off (DESIGN.md 6.0). It says what the page already shows only in words a first-time teacher
   needs: what to check, what comes next and why something is still locked. */

const KEY = "ft-stage-guide";

/** Off once the teacher turns it off or exports a file; one browser is one teacher's desk. */
export function useStageGuide() {
  const read = () => { try { return window.localStorage.getItem(KEY) !== "off"; } catch { return true; } };
  const [on, setOn] = useState(read);
  const off = () => {
    try { window.localStorage.setItem(KEY, "off"); } catch { /* private mode: off for this visit only */ }
    setOn(false);
  };
  return { on, off };
}

function problemsGuide(worksheet: Worksheet): string | null {
  const problems = worksheet.problems;
  if (!problems.length || sourceUnread(worksheet)) return null;  // the upload well and the scan card say it already
  const left = problems.filter((item) => !item.confirmed || !item.text.trim()).length;
  if (left) return "나눈 문항이 문제지와 같은지 보고 확인해 주세요. 모두 확인하면 해설지 양식을 골라요.";
  // A worksheet reopened here may be further along: the guide names the first step still to do, not a finished
  // one (QA 2026-11-21: "다음은 해설지 양식이에요" on a sheet whose form was already chosen).
  if (allApproved(worksheet)) return "문항을 모두 확인했어요. 해설도 모두 승인했으니 해설 편집에서 내보내면 돼요.";
  if (problems.some((item) => item.solution)) return "문항을 모두 확인했어요. 다음은 해설 편집이에요. 만든 해설을 읽고 승인해 주세요.";
  return worksheet.audience === "auto"
    ? "문항을 모두 확인했어요. 다음은 해설지 양식이에요."
    : "문항을 모두 확인했어요. 양식과 대상은 골라 두었으니 해설지 양식에서 해설 만들기를 누르면 돼요.";
}

function documentGuide(worksheet: Worksheet, { generating, dirty }: { readonly generating: boolean; readonly dirty: boolean }): string | null {
  const problems = worksheet.problems;
  if (generating) return "해설을 만드는 중이에요. 먼저 도착한 문항부터 읽고 승인할 수 있어요.";
  const drafts = problems.filter((item) => item.solution && item.solution.status !== "approved").length;
  if (drafts) return `문항마다 해설을 읽고, 고칠 곳은 고친 뒤 승인해 주세요. ${drafts}문항 남았어요.`;
  // A file takes the approved problems; the rest print without an explanation (QA 2026-11-08).
  if (problems.some((item) => !item.solution)) {
    return `해설이 없는 문항은 이유를 보고 다시 만들거나 직접 써 주세요. ${canExport(worksheet)
      ? "지금 내려받으면 그 문항은 문제만 실려요." : "승인한 문항이 있어야 내려받을 수 있어요."}`;
  }
  if (!allApproved(worksheet)) return null;
  return dirty ? "모든 문항이 승인됐어요. 저장하면 내려받을 수 있어요." : "모든 문항이 승인됐어요. 내보내기에서 PDF, 한글, Word로 받아요.";
}

export function stageGuide(stage: Stage, worksheet: Worksheet, state: { readonly generating: boolean; readonly dirty: boolean }): string | null {
  const problems = worksheet.problems;
  if (stage === "problems") return problemsGuide(worksheet);
  if (stage === "frame") {
    // What is still missing (the audience, unconfirmed problems) is the page's own notice; this says what happens next.
    return problems.some((item) => !item.solution)
      ? "해설 만들기를 누르면 문항마다 풀고 계산을 검산해요. 검산을 통과한 풀이만 해설이 돼요."
      : null;
  }
  return documentGuide(worksheet, state);
}

export function StageGuide({ text, onOff }: { readonly text: string | null; readonly onOff: () => void }) {
  if (!text) return null;
  return <aside className="stage-guide" aria-label="다음 할 일">
    <Lightbulb size={16} strokeWidth={1.75} aria-hidden className="stage-guide-icon" />
    <p>{text}</p>
    <Button variant="quiet" className="stage-guide-off" onClick={onOff}>안내 끄기</Button>
  </aside>;
}
