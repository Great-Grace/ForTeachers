import { describe, expect, it } from "vitest";
import type { Problem, Solution, Worksheet } from "./harness-contracts";
import { diffWorksheets } from "./version-diff";

const baseSolution: Solution = {
  title: "일차방정식",
  summary: "기본 풀이",
  steps: [
    { id: "step-1", heading: "양변 나누기", body: "양변을 2로 나눕니다.", latex: "x = 2" },
  ],
  finalAnswer: "x = 2",
  checks: [],
  status: "draft",
  model: null,
  contractStatus: "legacy_unverified", acknowledgedChecks: [],
};

function createProblem(id: string, number: string, text: string, solution: Solution | null = null): Problem {
  return {
    id,
    number,
    text,
    depth: "auto",
    memo: "",
    page: 1,
    confirmed: true,
    needsFigure: false,
    figureNote: "",
    figureFacts: [],
    figureFactsConfirmed: false,
    figureCaptions: {},
    figureLayout: {}, readIssues: [],
    solution,
  };
}

function createWorksheet(problems: Problem[], title = "수학 해설지", frame: "standard" | "lesson" | "mistakes" = "standard"): Worksheet {
  return {
    id: "ws-1",
    title,
    revision: 1,
    frame,
    audience: "auto",
    source: null,
    problems,
    updatedAt: "2026-10-15T00:00:00Z",
    jobId: null,
  };
}

describe("diffWorksheets 순수 비교 함수", () => {
  it("동일한 해설지는 diff.problems가 빈 배열이고 title, frame이 null이다", () => {
    // Given
    const p1 = createProblem("p1", "1", "2x = 4", baseSolution);
    const before = createWorksheet([p1]);
    const after = createWorksheet([{ ...p1 }]);

    // When
    const diff = diffWorksheets(before, after);

    // Then
    expect(diff.problems).toEqual([]);
    expect(diff.title).toBeNull();
    expect(diff.frame).toBeNull();
  });

  it("문항 추가 및 삭제를 올바르게 감지하고 순서는 after 순서 후 removed는 끝에 둔다", () => {
    // Given
    const p1 = createProblem("p1", "1", "첫 번째 문제");
    const p2 = createProblem("p2", "2", "두 번째 문제");
    const p3 = createProblem("p3", "3", "세 번째 문제");

    const before = createWorksheet([p1, p2]);
    const after = createWorksheet([p2, p3]);

    // When
    const diff = diffWorksheets(before, after);

    // Then
    expect(diff.problems).toHaveLength(2);
    expect(diff.problems[0].id).toBe("p3");
    expect(diff.problems[0].kind).toBe("added");
    expect(diff.problems[0].number).toBe("3");
    expect(diff.problems[0].text).toEqual({ before: "", after: "세 번째 문제" });

    expect(diff.problems[1].id).toBe("p1");
    expect(diff.problems[1].kind).toBe("removed");
    expect(diff.problems[1].number).toBe("1");
    expect(diff.problems[1].text).toEqual({ before: "첫 번째 문제", after: "" });
  });

  it("문항의 원문 텍스트 변경을 감지한다", () => {
    // Given
    const pBefore = createProblem("p1", "1", "2x = 4");
    const pAfter = createProblem("p1", "1", "2x = 6");

    const before = createWorksheet([pBefore]);
    const after = createWorksheet([pAfter]);

    // When
    const diff = diffWorksheets(before, after);

    // Then
    expect(diff.problems).toHaveLength(1);
    expect(diff.problems[0].kind).toBe("changed");
    expect(diff.problems[0].text).toEqual({ before: "2x = 4", after: "2x = 6" });
    expect(diff.problems[0].memo).toBeNull();
  });

  it("블록 body 변경 시 해당 field만 반환한다", () => {
    // Given
    const solBefore: Solution = {
      ...baseSolution,
      steps: [{ id: "step-1", heading: "양변 나누기", body: "양변을 2로 나눕니다.", latex: "x = 2" }],
    };
    const solAfter: Solution = {
      ...baseSolution,
      steps: [{ id: "step-1", heading: "양변 나누기", body: "양변을 3으로 나눕니다.", latex: "x = 2" }],
    };

    const before = createWorksheet([createProblem("p1", "1", "방정식", solBefore)]);
    const after = createWorksheet([createProblem("p1", "1", "방정식", solAfter)]);

    // When
    const diff = diffWorksheets(before, after);

    // Then
    expect(diff.problems).toHaveLength(1);
    const solutionDiff = diff.problems[0].solution;
    expect(solutionDiff).not.toBeNull();
    expect(solutionDiff?.kind).toBe("changed");
    expect(solutionDiff?.blocks).toHaveLength(1);

    const blockDiff = solutionDiff?.blocks[0];
    expect(blockDiff?.id).toBe("step-1");
    expect(blockDiff?.kind).toBe("changed");
    expect(blockDiff?.fields).toEqual([
      { field: "body", before: "양변을 2로 나눕니다.", after: "양변을 3으로 나눕니다." },
    ]);
  });

  it("검산 확인이 바뀌어도 버전 diff에 교사용 메모 변경이 생기지 않는다", () => {
    // Given: an edit replaces the check, and with it the note copied from that check
    const step = { id: "step-1", kind: "step" as const, edition: "both" as const, heading: "양변 나누기", body: "양변을 2로 나눕니다.", latex: "x = 2", edited: false, locked: false };
    const noteBefore = { id: "check-1", kind: "teacher_note" as const, edition: "teacher" as const, heading: "확인", body: "대입 검산 완료", edited: false, locked: false };
    const noteAfter = { id: "check-2", kind: "teacher_note" as const, edition: "teacher" as const, heading: "주의", body: "수정한 해설이에요.", edited: false, locked: false };
    const solBefore: Solution = {
      ...baseSolution,
      checks: [{ id: "check-1", status: "pass" as const, message: "대입 검산 완료" }],
      document: [step, noteBefore],
    };
    const solAfter: Solution = {
      ...baseSolution,
      checks: [{ id: "check-2", status: "warning" as const, message: "수정한 해설이에요." }],
      document: [{ ...step, body: "양변을 3으로 나눕니다.", edited: true }, noteAfter],
    };

    // When
    const diff = diffWorksheets(createWorksheet([createProblem("p1", "1", "방정식", solBefore)]),
      createWorksheet([createProblem("p1", "1", "방정식", solAfter)]));

    // Then: only the step the teacher changed is reported
    const blocks = diff.problems[0].solution?.blocks ?? [];
    expect(blocks.map((block) => ({ id: block.id, kind: block.kind }))).toEqual([{ id: "step-1", kind: "changed" }]);
  });

  it("해설 제목만 바뀌어도 판본 차이로 잡는다", () => {
    // Given: the same problem and explanation, with only the explanation title edited
    const before = createWorksheet([createProblem("p1", "1", "방정식", { ...baseSolution, title: "등식의 성질" })]);
    const after = createWorksheet([createProblem("p1", "1", "방정식", { ...baseSolution, title: "이항해서 풀기" })]);

    // When
    const diff = diffWorksheets(before, after);

    // Then: the title change is reported, not "판본 번호만 달라요"
    expect(diff.problems).toHaveLength(1);
    expect(diff.problems[0].solution?.title).toEqual({ before: "등식의 성질", after: "이항해서 풀기" });
    expect(diff.problems[0].solution?.blocks).toEqual([]);
    expect(diff.problems[0].solution?.status).toBeNull();
    expect(diff.problems[0].solution?.finalAnswer).toBeNull();
  });

  it("해설 정답 및 status 변경을 감지한다", () => {
    // Given
    const solBefore: Solution = {
      ...baseSolution,
      finalAnswer: "x = 2",
      status: "draft",
    };
    const solAfter: Solution = {
      ...baseSolution,
      finalAnswer: "x = 4",
      status: "approved",
    };

    const before = createWorksheet([createProblem("p1", "1", "방정식", solBefore)]);
    const after = createWorksheet([createProblem("p1", "1", "방정식", solAfter)]);

    // When
    const diff = diffWorksheets(before, after);

    // Then
    expect(diff.problems).toHaveLength(1);
    const solutionDiff = diff.problems[0].solution;
    expect(solutionDiff).not.toBeNull();
    expect(solutionDiff?.status).toEqual({ before: "draft", after: "approved" });
    expect(solutionDiff?.finalAnswer).toEqual({ before: "x = 2", after: "x = 4" });
  });

  it("해설 생성 시 added로 감지하고 전체 블록과 상태를 기록한다", () => {
    // Given
    const before = createWorksheet([createProblem("p1", "1", "방정식", null)]);
    const after = createWorksheet([createProblem("p1", "1", "방정식", baseSolution)]);

    // When
    const diff = diffWorksheets(before, after);

    // Then
    expect(diff.problems).toHaveLength(1);
    const solutionDiff = diff.problems[0].solution;
    expect(solutionDiff).not.toBeNull();
    expect(solutionDiff?.kind).toBe("added");
    expect(solutionDiff?.status).toEqual({ before: "", after: "draft" });
    expect(solutionDiff?.finalAnswer).toEqual({ before: "", after: "x = 2" });
    expect(solutionDiff?.blocks.length).toBeGreaterThan(0);
    expect(solutionDiff?.blocks.every((b) => b.kind === "added")).toBe(true);
  });

  it("제목과 양식의 변경을 감지한다", () => {
    // Given
    const before = createWorksheet([], "이전 제목", "standard");
    const after = createWorksheet([], "새 제목", "lesson");

    // When
    const diff = diffWorksheets(before, after);

    // Then
    expect(diff.title).toEqual({ before: "이전 제목", after: "새 제목" });
    expect(diff.frame).toEqual({ before: "standard", after: "lesson" });
  });

  it("해설 대상이 바뀌면 audience 변경을 반환하고, 같으면 null이다", () => {
    // Given: a version made for 중1-1, now set to 고1-1
    const before = { ...createWorksheet([]), audience: "m1s1" as const };
    const after = { ...createWorksheet([]), audience: "h1s1" as const };

    // When / Then
    expect(diffWorksheets(before, after).audience).toEqual({ before: "m1s1", after: "h1s1" });
    expect(diffWorksheets(before, { ...before }).audience).toBeNull();
  });
});
