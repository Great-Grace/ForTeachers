import { describe, expect, it } from "vitest";
import { newProblem } from "./client";
import type { Solution, Worksheet } from "./client";
import { withArrivedDrafts } from "./useJobWatch";

const draft: Solution = {
  title: "초안", summary: "", steps: [{ id: "step-1", heading: "", body: "풀이", latex: "x=2" }],
  finalAnswer: "2", checks: [], acknowledgedChecks: [], status: "draft", model: null,
};
function worksheet(revision: number, solutions: (Solution | null)[]): Worksheet {
  return {
    id: "worksheet-1", title: "해설지", revision, frame: "standard", audience: "h1s1", source: null,
    problems: solutions.map((solution, i) => ({ ...newProblem(i), id: `p${i}`, text: `x=${i}`, confirmed: true, solution, figureCaptions: {} })),
    updatedAt: "2026-10-25T00:00:00Z", jobId: "job",
  };
}

describe("제작 중에 도착한 해설 초안", () => {
  it("화면에 해설이 없는 문항만 서버 초안으로 채우고, 선생님의 승인과 판본 기준은 그대로 둔다", () => {
    // Given: the teacher approved problem 1 on screen; the server has since saved problem 2's draft
    const local = worksheet(3, [{ ...draft, status: "approved" }, null, null]);
    const saved = worksheet(5, [draft, draft, null]);
    // When
    const merged = withArrivedDrafts(local, saved);
    // Then
    expect(merged.problems.map((p) => p.solution?.status ?? null)).toEqual(["approved", "draft", null]);
    expect(merged.revision).toBe(3);
  });
});
