import { afterEach, describe, expect, it } from "vitest";
import { newProblem } from "./client";
import type { Problem, Solution, Worksheet } from "./client";
import { stageGuide } from "./StageGuide";

function solution(status: Solution["status"]): Solution {
  return {
    title: "풀이", summary: "", finalAnswer: "$x=4$", checks: [], acknowledgedChecks: [], status, model: null,
    contractStatus: "legacy_unverified", verification: "verified",
    steps: [{ heading: "옮긴다", body: "양변에서 3을 빼면", latex: "2x=8" }],
  };
}
function problem(index: number, patch: Partial<Problem> = {}): Problem {
  return { ...newProblem(index), text: `${index + 1}번 문제`, ...patch };
}
function worksheet(problems: Problem[], patch: Partial<Worksheet> = {}): Worksheet {
  return { id: "w1", title: "해설지", revision: 1, frame: "standard", audience: "m3s1", source: null, problems, updatedAt: "", jobId: null, ...patch };
}
const idle = { generating: false, dirty: false };

afterEach(() => window.localStorage.clear());

describe("단계 안내", () => {
  it("문항 확인: 남은 문항이 있으면 확인을, 다 확인하면 다음 단계를 말한다", () => {
    expect(stageGuide("problems", worksheet([]), idle)).toBeNull();
    expect(stageGuide("problems", worksheet([problem(0), problem(1, { confirmed: true })]), idle)).toContain("확인해 주세요");
    expect(stageGuide("problems", worksheet([problem(0, { confirmed: true })], { audience: "auto" }), idle)).toContain("다음은 해설지 양식");
  });

  it("문항 확인: 다시 연 해설지가 더 나아가 있으면 끝난 단계 대신 남은 단계를 말한다", () => {
    // Given: every problem confirmed, then the form chosen, a draft made, and every explanation approved
    const confirmed = problem(0, { confirmed: true });
    // Then
    expect(stageGuide("problems", worksheet([confirmed]), idle)).toContain("해설 만들기를 누르면");
    expect(stageGuide("problems", worksheet([confirmed]), idle)).not.toContain("다음은 해설지 양식");
    expect(stageGuide("problems", worksheet([{ ...confirmed, solution: solution("draft") }]), idle)).toContain("다음은 해설 편집");
    expect(stageGuide("problems", worksheet([{ ...confirmed, solution: solution("approved") }]), idle)).toContain("내보내면 돼요");
  });

  it("양식: 만들 문항이 있을 때만 다음에 일어날 일을 말하고, 빠진 대상은 페이지 안내에 맡긴다", () => {
    const ready = [problem(0, { confirmed: true })];
    expect(stageGuide("frame", worksheet(ready, { audience: "auto" }), idle)).toContain("검산");
    expect(stageGuide("frame", worksheet([problem(0, { confirmed: true, solution: solution("draft") })]), idle)).toBeNull();
  });

  it("해설 편집: 만드는 중, 검토할 초안, 해설 없는 문항, 저장 전, 내려받기를 차례로 안내한다", () => {
    const draft = [problem(0, { confirmed: true, solution: solution("draft") }), problem(1, { confirmed: true, solution: solution("approved") })];
    expect(stageGuide("document", worksheet(draft), { generating: true, dirty: false })).toContain("만드는 중");
    expect(stageGuide("document", worksheet(draft), idle)).toContain("1문항 남았어요");
    expect(stageGuide("document", worksheet([problem(0, { confirmed: true })]), idle)).toContain("해설이 없는 문항");
    const approved = worksheet([problem(0, { confirmed: true, solution: solution("approved") })]);
    expect(stageGuide("document", approved, { generating: false, dirty: true })).toContain("저장하면");
    expect(stageGuide("document", approved, idle)).toContain("내보내기");
  });

  it("해설 편집: 승인한 문항이 있으면 해설 없는 문항은 문제만 실린다고, 없으면 승인해야 받을 수 있다고 말한다", () => {
    // QA 2026-11-08: a failed problem no longer holds back the file, so the guide must not say every problem is needed
    const partial = worksheet([problem(0, { confirmed: true, solution: solution("approved") }), problem(1, { confirmed: true })]);
    expect(stageGuide("document", partial, idle)).toContain("문제만 실려요");
    expect(stageGuide("document", partial, idle)).not.toContain("모두 승인해야");
    const none = worksheet([problem(0, { confirmed: true })]);
    expect(stageGuide("document", none, idle)).toContain("승인한 문항이 있어야 내려받을 수 있어요");
  });
});
