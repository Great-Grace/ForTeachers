import { describe, expect, it } from "vitest";
import { emptyChoices, keepNumberRun, nextProblemNumber } from "./client";
import { SAMPLE_WORKSHEET, sampleFile } from "./sample";
import { reopenStage } from "./useWorkspace";

describe("문항 번호와 선지 점검", () => {
  it("옮긴 문항은 자리의 번호를 따르고, 차례가 아닌 번호는 문항에 남는다", () => {
    const ids = (list: { id: string; number: string }[]) => list.map((p) => `${p.id}:${p.number}`).join(" ");
    const before = [{ id: "a", number: "13" }, { id: "b", number: "14" }, { id: "c", number: "15" }];
    expect(ids(keepNumberRun(before, [before[1], before[0], before[2]]))).toBe("b:13 a:14 c:15");
    const named = [{ id: "a", number: "가" }, { id: "b", number: "나" }];
    expect(ids(keepNumberRun(named, [named[1], named[0]]))).toBe("b:나 a:가");
    const gap = [{ id: "a", number: "1" }, { id: "b", number: "3" }];
    expect(ids(keepNumberRun(gap, [gap[1], gap[0]]))).toBe("b:3 a:1");
    expect(ids(keepNumberRun(before, [before[0], before[2]]))).toBe("a:13 c:14");
  });

  it("목록에서 열면 해설이 있을 때 편집, 없을 때 문항 확인으로 간다", () => {
    const problem = { confirmed: true, text: "문제", solution: null } as never;
    expect(reopenStage({ problems: [] })).toBe("problems");
    expect(reopenStage({ problems: [problem] })).toBe("problems");
    expect(reopenStage({ problems: [{ ...(problem as object), solution: {} } as never] })).toBe("document");
  });

  it("추가한 문항은 남아 있는 번호와 겹치지 않는다", () => {
    expect(nextProblemNumber([{ number: "1" }, { number: "3" }, { number: "4" }])).toBe("5");
    expect(nextProblemNumber([{ number: "13" }, { number: "14" }])).toBe("15");
    expect(nextProblemNumber([])).toBe("1");
    expect(nextProblemNumber([{ number: "가" }, { number: "나" }])).toBe("3");
  });

  it("비어 있는 선지만 순서대로 짚는다", () => {
    expect(emptyChoices("해는?\n① 2  ② 3  ③   ④ 5  ⑤ 6")).toEqual(["③"]);
    expect(emptyChoices("① 2 ② ③ 4 ④")).toEqual(["②", "④"]);
    expect(emptyChoices("해는?\n① 2  ② 3  ③ 7  ④ 5  ⑤ 6")).toEqual([]);
    expect(emptyChoices("① $x=1$\n② $x=2$")).toEqual([]);
    expect(emptyChoices("선지가 없는 서술형 문제")).toEqual([]);
  });
});

describe("예제 문제지", () => {
  it("번호가 붙은 네 문항이고 교재 원문이 아니라 직접 쓴 글이다", () => {
    const numbered = SAMPLE_WORKSHEET.text.split("\n").filter((line) => /^\d+\. /.test(line));
    expect(numbered).toHaveLength(4);
    const file = sampleFile();
    expect(file.name).toBe("예제 문제지.txt");
    expect(file.type).toBe("text/plain");
    expect(file.size).toBe(new TextEncoder().encode(SAMPLE_WORKSHEET.text).length);
  });
});
