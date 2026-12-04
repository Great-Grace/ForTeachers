import { describe, expect, it } from "vitest";
import { railPreview } from "./doc-blocks";

/** The rail line's default budget (`RAIL_PREVIEW_CHARS` in doc-blocks.ts), spelled out so the cut is checked against a number. */
const LIMIT = 80;

/* The rail line never shows a piece of a formula: the budget cut falls between segments (QA 2026-11-18, a lone `²`
   and a bracket were left at the edge of the 문항 목록 rail). */

const spans = (text: string) => (text.match(/\$/g) ?? []).length;

describe("레일 미리보기 자르기", () => {
  it("예산 안의 글은 공백만 정리해 그대로 둔다", () => {
    expect(railPreview("이차방정식  $x^2-5x+6=0$의\n두 근을 구하시오.")).toBe("이차방정식 $x^2-5x+6=0$의 두 근을 구하시오.");
    expect(railPreview("다음을 구하시오....")).toBe("다음을 구하시오");
  });

  it("예산을 넘기면 수식은 통째로만 남기고, 걸치는 수식은 빼고 말줄임표로 끝낸다", () => {
    const text = `${"가".repeat(LIMIT - 5)} $\\frac{a^2}{b}$ 뒤의 글`;
    const line = railPreview(text);
    expect(line.length).toBeLessThanOrEqual(LIMIT + 1);
    expect(line.endsWith("…")).toBe(true);
    expect(line).not.toContain("\\frac");
    expect(line).not.toContain("$");
    expect(spans(line) % 2).toBe(0);
  });

  it("글 조각 중간에서 잘릴 때도 그 뒤 수식이 반쪽만 남는 일은 없다", () => {
    const text = `함수 $f(x)=x^3-3x^2+ax+b$에 대하여 ${"조건".repeat(30)} $\\sqrt{3}$ 이고 $x^2$ 끝`;
    const line = railPreview(text);
    expect(line.endsWith("…")).toBe(true);
    expect(line).toContain("$f(x)=x^3-3x^2+ax+b$");
    expect(spans(line) % 2).toBe(0);  // every span closed: no formula left open at the cut
  });

  it("예산보다 긴 수식으로 시작하는 글은 그 수식을 통째로 보여 준다", () => {
    const formula = `$${"x+".repeat(60)}1$`;
    const line = railPreview(`${formula} 의 값을 구하시오.`);
    expect(line).toBe(`${formula}…`);
  });
});
