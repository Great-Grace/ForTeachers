import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { MathText, RichText } from "./DocBlocks";
import { endsInDigit, isValidMath, mathMarkup, mathSegments, mathSpeech } from "./math";

describe("inline math", () => {
  it("splits prose and $math$ segments with stable offsets", () => {
    expect(mathSegments("양변에서 $3$을 빼면 $2x=8$")).toEqual([
      { start: 0, math: false, value: "양변에서 " }, { start: 5, math: true, value: "3" },
      { start: 8, math: false, value: "을 빼면 " }, { start: 13, math: true, value: "2x=8" },
    ]);
  });

  it("renders server LaTeX inline, including Korean combination notation", () => {
    expect(mathMarkup("{}_{5}\\mathrm{C}_{2} = 10", false)).toContain("katex");
    expect(mathMarkup("\\log_{2}{8} = 3", false)).not.toContain("katex-display");
  });
});

describe("$$ blocks in a recognised problem", () => {
  it("reads $$x$$ as the formula x, so the $…$ after it still pair as before", () => {
    // Given: a block written inline, then an ordinary inline formula (the shape of the 2027-09 QA problems)
    const segments = mathSegments("식 $$x^2-4=0$$ 의 해 $x=2$ 를 구하시오.");
    // Then
    expect(segments.map((s) => [s.math, s.value])).toEqual([
      [false, "식 "], [true, "x^2-4=0"], [false, " 의 해 "], [true, "x=2"], [false, " 를 구하시오."],
    ]);
    expect(segments.map((s) => s.start)).toEqual([0, 2, 13, 18, 23]);
  });

  it("keeps a block that stands on its own line on its line: the text's line breaks stay around it", () => {
    const segments = mathSegments("조건:\n$$a+b=3$$\n① 1");
    expect(segments.map((s) => [s.math, s.value])).toEqual([[false, "조건:\n"], [true, "a+b=3"], [false, "\n① 1"]]);
  });

  it("leaves ordinary pairs, an empty $$ and a lone $ as they were", () => {
    expect(mathSegments("$a$ 와 $b$").map((s) => [s.math, s.value])).toEqual([[true, "a"], [false, " 와 "], [true, "b"]]);
    expect(mathSegments("값 $$ 없음").map((s) => [s.math, s.value])).toEqual([[false, "값 $$ 없음"]]);
    expect(mathSegments("가격 $5 이상").map((s) => [s.math, s.value])).toEqual([[false, "가격 $5 이상"]]);
    expect(mathSegments("$a$$b$").map((s) => [s.math, s.value])).toEqual([[true, "a"], [true, "b"]]);
  });
});

describe("Hangul inside math", () => {
  // What a reader sees: KaTeX's HTML (a MathML copy, if one ever comes back, repeats the TeX source and is dropped).
  const html = (text: string) => renderToStaticMarkup(createElement(RichText, { text }))
    .replace(/<span class="katex-mathml">.*?<\/span><span class="katex-html"/g, '<span class="katex-html"');

  it("renders a boxed blank and a 보기 label in \\text instead of showing the source", () => {
    for (const formula of ["\\boxed{(가)}", "x=\\boxed{(나)}", "\\text{ㄱ}", "\\text{ㄱ, ㄴ}"]) {
      const out = html(`값은 $${formula}$ 이다.`);
      expect(out, formula).toContain("katex");
      expect(out, formula).not.toContain("<code>");
      expect(out, formula).not.toContain("$");
      expect(out, formula).not.toContain("\\");
    }
  });

  it("is valid in a formula field (the page prints it: server/tests/test_pdf_export.py HangulInMathTests)", () => {
    expect(isValidMath("x=\\boxed{(나)}")).toBe(true);
    expect(isValidMath("\\text{ㄱ, ㄴ}")).toBe(true);
  });

  it("still refuses what LaTeX would refuse, and RichText shows that source as written", () => {
    expect(isValidMath("\\frac{1}{")).toBe(false);
    expect(isValidMath("\\nosuchcommand{x}")).toBe(false);
    expect(html("값은 $\\frac{1}{$ 이다.")).toContain("<code>\\frac{1}{</code>");
  });

  it("shows a $$ formula and a boxed blank together as rendered math (UC-C03's shape)", () => {
    const out = html("다음 $$x^2-4=0$$ 의 해는 $\\boxed{(가)}$ 이다.");
    expect(out.match(/class="katex"/g)?.length).toBe(2);
    expect(out).not.toContain("$");
    expect(out).not.toContain("\\boxed");
  });
});

describe("rendered math in the accessibility tree", () => {
  it("names every rendered formula with readable text while the drawing stays hidden (QA 2026-11-21)", () => {
    // Given: the read-only problem text and solution body an approved problem shows
    const inline = renderToStaticMarkup(createElement(RichText, { text: "일차방정식 $2x+3=7$의 해를 구하시오." }));
    const block = renderToStaticMarkup(createElement(MathText, { value: "x = \\frac{7-3}{2}" }));
    // Then: a named math node per formula; the KaTeX drawing is aria-hidden and no unnamed MathML copy is left
    expect(inline).toContain('role="math" aria-label="2x+3=7"');
    expect(block).toContain('role="math" aria-label="x = (7−3)/(2)"');
    for (const html of [inline, block]) {
      expect(html).toContain('class="katex-html" aria-hidden="true"');
      expect(html).not.toContain("katex-mathml");
    }
  });

  it("reads common notation as text without changing a value", () => {
    expect(mathSpeech("x^2 - 4x + 4 \\le 0")).toBe("x² − 4x + 4 ≤ 0");
    expect(mathSpeech("x^{2n+1}")).toBe("x^(2n+1)");
    expect(mathSpeech("\\sqrt{3} \\times \\dfrac{1}{2}")).toBe("√(3) × (1)/(2)");
    expect(mathSpeech("\\boxed{(가)}")).toBe("(가)");
    expect(mathSpeech("{}_{5}\\mathrm{C}_{2} = 10")).toBe("_5C_2 = 10");
  });
});

describe("조사 앞 간격", () => {
  it("숫자로 끝나는 수식 뒤에만 조사와 띄운다", () => {
    expect(endsInDigit("x=8")).toBe(true);
    expect(endsInDigit("\\overline{CH}")).toBe(false);
    expect(endsInDigit("\\frac{2}{3}")).toBe(false);
    const gapped = renderToStaticMarkup(createElement(RichText, { text: "따라서 $x=8$이다." }));
    const flush = renderToStaticMarkup(createElement(RichText, { text: "$\\overline{CH}$가 수직이다." }));
    expect(gapped).toContain("before-hangul");
    expect(flush).not.toContain("before-hangul");
  });
});
