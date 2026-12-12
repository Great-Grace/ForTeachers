import { ParseError, renderToString } from "katex";

/** Rendered formulas by text: the same formula appears in the rail, the editor and the print copy, and every
 * keystroke in a problem re-renders them all. Parse errors are not cached, so they still throw to the caller. */
const rendered = new Map<string, string>();
const CACHE_LIMIT = 2000;

/** KaTeX refuses input LaTeX would not accept. Two of its rules are about Hangul and jamo inside math — a boxed
 * blank `\boxed{(가)}`, a 보기 label `\text{ㄱ, ㄴ}` — which recognised problems write and the page prints, so those
 * two are let through (9 of 408 QA problem texts showed their source for this, 2026-11-17). Since KaTeX 0.19 a jamo
 * in `\text` also reports `symbolNotInFont` (the warning KaTeX 0.18 printed to the console for it), so that code is
 * let through too. Every other rule still throws, and the caller shows the source instead of a wrong rendering. */
function strict(code: string): "ignore" | "error" {
  return code === "unicodeTextInMathMode" || code === "unknownSymbol" || code === "symbolNotInFont" ? "ignore" : "error";
}

export function mathMarkup(value: string, displayMode = true): string {
  const key = `${displayMode ? "D" : "I"}${value}`;
  const hit = rendered.get(key);
  if (hit !== undefined) return hit;
  // HTML only: the drawn formula is aria-hidden and the element that holds it carries mathSpeech as its name
  // (MathText, RichText). KaTeX's own MathML copy reached some screen readers as nothing at all (QA 2026-11-21).
  const html = renderToString(value, {
    displayMode, output: "html", trust: false, strict, throwOnError: true, maxExpand: 100, maxSize: 10,
  });
  if (rendered.size >= CACHE_LIMIT) rendered.delete(rendered.keys().next().value as string);
  rendered.set(key, html);
  return html;
}

/** One `$formula$` or `$$formula$$` span. The two dollars of a `$$` block pair with each other (the backreference),
 * so a block in a problem text does not flip every later `$…$` between text and math (22 of 408 QA problem texts
 * showed their source for this, 2026-11-17). A lone `$`, an empty `$$` and a formula over 400 characters are text,
 * as before. The same rule is server/export_document.py MATH_SPAN. */
const MATH_SPAN = /(\$\$?)([^$]{1,400})\1/g;

/** Splits prose into text and math segments. A `$$` block is set inline like `$…$`; the text's own line breaks
 * around it keep a block that stands on its line on its line. */
export function mathSegments(text: string): { readonly start: number; readonly math: boolean; readonly value: string }[] {
  const segments: { start: number; math: boolean; value: string }[] = [];
  let last = 0;
  for (const match of text.matchAll(MATH_SPAN)) {
    const at = match.index ?? 0;
    if (at > last) segments.push({ start: last, math: false, value: text.slice(last, at) });
    segments.push({ start: at, math: true, value: match[2] });
    last = at + match[0].length;
  }
  if (last < text.length) segments.push({ start: last, math: false, value: text.slice(last) });
  return segments;
}

export function isValidMath(value: string | null): boolean {
  if (!value) return true;
  try { mathMarkup(value); return true; }
  catch (error) { if (error instanceof ParseError) return false; throw error; }
}

const SPOKEN: Record<string, string> = {
  le: "≤", leq: "≤", ge: "≥", geq: "≥", ne: "≠", neq: "≠", lt: "<", gt: ">", times: "×", div: "÷", cdot: "·",
  pm: "±", mp: "∓", infty: "∞", pi: "π", theta: "θ", alpha: "α", beta: "β", gamma: "γ", omega: "ω", circ: "°",
  in: "∈", notin: "∉", cup: "∪", cap: "∩", subset: "⊂", subseteq: "⊆", emptyset: "∅", varnothing: "∅",
  angle: "∠", triangle: "△", perp: "⊥", parallel: "∥", therefore: "∴", because: "∵", sim: "∼", approx: "≈",
  rightarrow: "→", Rightarrow: "⇒", leftrightarrow: "↔", Leftrightarrow: "⇔", to: "→", ldots: "…", cdots: "⋯",
  quad: " ", qquad: " ", left: "", right: "", displaystyle: "",
};
const SUPERSCRIPT: Record<string, string> = { 0: "⁰", 1: "¹", 2: "²", 3: "³", 4: "⁴", 5: "⁵", 6: "⁶", 7: "⁷", 8: "⁸", 9: "⁹", "-": "⁻", n: "ⁿ" };

/** The formula as plain text for a screen reader and the accessibility tree: x^2 \le 4 reads "x² ≤ 4", \frac{1}{2}
 * "(1)/(2)", \sqrt{3} "√(3)", \boxed{(가)} "(가)". Only the look changes; nothing is computed. */
export function mathSpeech(latex: string): string {
  let text = latex.replace(/\\(dfrac|tfrac)/g, "\\frac");
  const group = String.raw`\{([^{}]*)\}`;
  for (let round = 0; round < 8; round += 1) {
    const before = text;
    text = text
      .replace(new RegExp(String.raw`\\frac\s*${group}\s*${group}`, "g"), "($1)/($2)")
      .replace(new RegExp(String.raw`\\sqrt\s*\[([^\]]*)\]\s*${group}`, "g"), "$1√($2)")
      .replace(new RegExp(String.raw`\\sqrt\s*${group}`, "g"), "√($1)")
      .replace(new RegExp(String.raw`\\(?:text|mathrm|mathbf|mathit|operatorname|boxed|overline|mathbb)\s*${group}`, "g"), "$1");
    if (text === before) break;
  }
  text = text
    .replace(/\^(?:\{([0-9n-]+)\}|([0-9]))/g, (_, braced: string | undefined, digit: string | undefined) =>
      [...(braced ?? digit ?? "")].map((c) => SUPERSCRIPT[c]).join(""))
    .replace(/\^\{([^{}]*)\}/g, "^($1)")
    .replace(/\\([A-Za-z]+)/g, (_, name: string) => SPOKEN[name] ?? name)
    .replace(/\\./g, " ")
    .replace(/[{}]/g, "")
    .replace(/-/g, "−");
  return text.replace(/\s+/g, " ").trim();
}

/** Math whose last character, as written, is a digit: the one a following Hangul particle can be misread with
 * ("$8$이다" as "80이다"), so only it gets a gap before the particle (src/DocBlocks.tsx, server/pdf_export.py). */
export function endsInDigit(math: string): boolean {
  return /[0-9]\s*$/.test(math);
}
