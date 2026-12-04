// Screen-wide checks run after every use-case step. Each finding names a rule from docs/product/USE_CASES.md §2
// (the "always true" list), so a failing run points at the contract it broke. Severity "error" fails the use case;
// "warn" is reported for review.
//
// Every function down to `scan` runs in the page: `inspect` sends their source text there (IN_PAGE), so they may use
// each other and the DOM but nothing else from this module, and no imports. A rule reports through `add(rule,
// severity, detail, element)`; `scan` calls the rules in the order their findings are listed.

function describe(el) {
  const parts = [];
  for (let node = el; node && node.nodeType === 1 && parts.length < 4; node = node.parentElement) {
    const cls = typeof node.className === "string" && node.className.trim() ? `.${node.className.trim().split(/\s+/)[0]}` : "";
    parts.unshift(`${node.tagName.toLowerCase()}${node.id ? `#${node.id}` : cls}`);
  }
  return parts.join(" > ");
}

function visible(el) {
  if (!(el instanceof Element)) return false;
  const rect = el.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return false;
  for (let node = el; node; node = node.parentElement) {
    const style = getComputedStyle(node);
    if (style.display === "none" || style.visibility === "hidden" || Number(style.opacity) === 0) return false;
    if (node.hasAttribute("hidden")) return false;
  }
  return true;
}

/** Every visible text node with its parent, in document order (inputs are the teacher's own source and are exempt). */
function visibleTexts() {
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const texts = [];
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const parent = node.parentElement;
    if (!parent || !node.textContent.trim()) continue;
    if (parent.closest("script, style, noscript, textarea, input, code, pre, .katex, .math-input, [contenteditable=true]")) continue;
    if (!visible(parent)) continue;
    texts.push([node.textContent, parent]);
  }
  return texts;
}

/** An ancestor below <body> clips or scrolls the element sideways, so it cannot widen the page. */
function clippedSideways(el) {
  for (let node = el.parentElement; node && node !== document.body; node = node.parentElement) {
    if (getComputedStyle(node).overflowX !== "visible") return true;
  }
  return false;
}

// R1 no horizontal scroll of the page (DESIGN 8: 200% zoom without horizontal scroll).
function horizontalScroll(add) {
  const vw = window.innerWidth;
  const root = document.scrollingElement;
  if (root.scrollWidth <= vw + 1) return;
  const offenders = [];
  for (const el of document.body.querySelectorAll("*")) {
    if (offenders.length >= 3) break;
    const rect = el.getBoundingClientRect();
    if (rect.right > vw + 1 && rect.width > 0 && visible(el) && !clippedSideways(el)) offenders.push(`${describe(el)} right=${Math.round(rect.right)}`);
  }
  add("R1-horizontal-scroll", "error", `page is ${root.scrollWidth}px wide in a ${vw}px viewport; ${offenders.join("; ")}`);
}

// R2 no raw LaTeX or dollar math in visible text.
function rawMath(add, texts) {
  const RAW = /\\(frac|dfrac|sqrt|overline|times|cdot|left|right|leq?|geq?|angle|circ|pi|theta|alpha|beta|text|mathrm|begin|end)\b|\$[^$\n]{1,80}\$|\^\{|_\{/;
  for (const [text, parent] of texts) {
    if (RAW.test(text)) { add("R2-raw-math", "error", JSON.stringify(text.trim().slice(0, 90)), parent); break; }
  }
}

// R3 no developer text: unfilled values, English errors, stack traces.
function developerText(add, texts) {
  const DEV = /\bundefined\b|\bNaN\b|\[object Object\]|\bnull\b|Traceback|Exception|Error:|Failed to fetch|Unexpected token|Request input|Internal Server|is invalid|not found\b/;
  for (const [text, parent] of texts) {
    const match = DEV.exec(text);
    if (match) { add("R3-developer-text", "error", `${JSON.stringify(match[0])} in ${JSON.stringify(text.trim().slice(0, 90))}`, parent); break; }
  }
}

/** The text of the elements aria-labelledby points at, "" without the attribute. */
function labelledByText(el) {
  return (el.getAttribute("aria-labelledby") || "").split(/\s+/).map((id) => document.getElementById(id)?.textContent ?? "").join("");
}

/** The text of the control's <label>s; null or undefined for an element that cannot have one. */
function labelsText(el) {
  return el.labels && [...el.labels].map((l) => l.textContent).join("");
}

/** The first name a control offers, in the order a screen reader looks for one. */
function controlName(el) {
  return el.getAttribute("aria-label") || labelledByText(el) || labelsText(el) || el.textContent || el.getAttribute("title") || el.getAttribute("alt")
    || el.querySelector("img[alt]")?.getAttribute("alt") || "";
}

/** A control counts when it is visible, or when it is an input drawn through its visible label. */
function controlShown(el) {
  return visible(el) || Boolean(el.matches("input") && el.labels?.[0] && visible(el.labels[0]));
}

// R4 every control has a name.
function unnamedControls(add) {
  for (const el of document.querySelectorAll("button, a[href], input:not([type=hidden]), select, textarea, [role=button], [role=tab], [role=radio], [role=checkbox], [role=switch], [role=menuitem]")) {
    if (!controlShown(el)) continue;
    if (!controlName(el).trim()) add("R4-unnamed-control", "error", el.outerHTML.slice(0, 120), el);
  }
}

// R5 ids are unique (labels, aria-describedby and skip links depend on it).
function duplicateIds(add) {
  const seen = new Map();
  for (const el of document.querySelectorAll("[id]")) {
    if (el.closest("svg, .katex")) continue;
    seen.set(el.id, (seen.get(el.id) ?? 0) + 1);
  }
  for (const [id, count] of seen) if (count > 1) add("R5-duplicate-id", "error", `#${id} x${count}`);
}

// R6 images say what they show.
function imageAlt(add) {
  for (const img of document.querySelectorAll("img")) {
    if (visible(img) && !img.hasAttribute("alt")) add("R6-image-alt", "error", img.src.slice(0, 80), img);
  }
}

/** Whether the touch-target rule applies to this control. */
function isTouchTarget(el) {
  if (!visible(el) || el.closest(".katex, .ft-print-root, .sr-only")) return false;
  if (el.matches("input[type=radio], input[type=checkbox]") && el.labels?.[0]) return false;  // the label is the target
  if (el.matches("a") && el.closest("p, li") && !el.matches(".button, .skip-link")) return false;  // inline links in text
  return true;
}

/** The size a finger can hit: the control's box, widened by an absolutely placed ::before or ::after. */
function hitArea(el) {
  const rect = el.getBoundingClientRect();
  let width = rect.width;
  let height = rect.height;
  for (const pseudo of ["::before", "::after"]) {
    const style = getComputedStyle(el, pseudo);
    if (style.content === "none" || style.position !== "absolute") continue;
    const inset = (value) => (value.endsWith("px") ? Math.min(0, Number.parseFloat(value)) : 0);
    width = Math.max(width, rect.width - inset(style.left) - inset(style.right));
    height = Math.max(height, rect.height - inset(style.top) - inset(style.bottom));
  }
  return { width, height };
}

// R7 touch targets: 44x44 CSS px on touch screens (DESIGN 5), counting a pseudo-element hit area.
function touchTargets(add) {
  for (const el of document.querySelectorAll("button, a[href], input:not([type=hidden]), select, [role=button], [role=tab], [role=radio], summary")) {
    if (!isTouchTarget(el)) continue;
    const { width, height } = hitArea(el);
    if (width < 43.5 || height < 43.5) add("R7-touch-target", width < 24 || height < 24 ? "error" : "warn", `${Math.round(width)}x${Math.round(height)} ${JSON.stringify((el.getAttribute("aria-label") || el.textContent || "").trim().slice(0, 30))}`, el);
  }
}

/** The element hides overflow without saying so: not with an ellipsis, and not as a deliberately clipped box. */
function hidesOverflow(el) {
  const style = getComputedStyle(el);
  if (style.overflow === "visible" && style.overflowX === "visible") return false;
  return !(style.textOverflow === "ellipsis" || style.clip !== "auto" || style.clipPath !== "none" || el.clientWidth <= 1);
}

/** Its content is wider than its box, or taller where the box does not scroll. */
function overflows(el) {
  const style = getComputedStyle(el);
  return el.scrollWidth > el.clientWidth + 2 || el.scrollHeight > el.clientHeight + 2 && style.overflowY !== "auto" && style.overflowY !== "scroll";
}

// R8 text is never cut off without an ellipsis.
function clippedText(add) {
  for (const el of document.querySelectorAll("button, label, h1, h2, h3, .notice, [role=status], [role=alert], .problem-item-heading, .saved-item, .stage-nav button, .field-hint, .toast")) {
    if (!visible(el) || el.closest(".sr-only")) continue;
    if (hidesOverflow(el) && overflows(el)) add("R8-clipped-text", "warn", JSON.stringify(el.textContent.trim().slice(0, 50)), el);
  }
}

// R9 copy speaks 해요체 (DESIGN 7). Teacher content and the explanation's -다 문체 are exempt.
function tone(add, texts) {
  // Teacher content (problem text, explanation blocks, printed specimens) follows the document's own rules
  // (TYPESETTING_SPEC, -다 문체), not the app's 해요체 copy rules.
  const CONTENT = ".ft-print-root, .problem-tile, .problem-item-text, .problem-preview, .rich-preview, .block-prose, .solution-editor .doc-block, .compare-body, .diff-cell-body, .assist-compare, .source-pane, .recognition-pane, .methods-path, .wrong-example, .version-compare, .proof-review li";
  const STUB = /증명 문제입니다/;  // the offline generator's own fixed strings
  for (const [text, parent] of texts) {
    if (parent.closest(CONTENT)) continue;
    if (/(습니다|입니다|십시오|합니까)[.!?]?/.test(text) && !STUB.test(text)) { add("R9-tone", "warn", JSON.stringify(text.trim().slice(0, 80)), parent); break; }
  }
}

function parseColor(value) {
  const m = /rgba?\(([^)]+)\)/.exec(value);
  if (!m) return null;
  const parts = m[1].split(/[\s,/]+/).filter(Boolean).map(Number);
  return { r: parts[0], g: parts[1], b: parts[2], a: parts.length > 3 ? parts[3] : 1 };
}

function luminance({ r, g, b }) {
  const f = (c) => { const s = c / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; };
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
}

/** The colour behind an element: its own and its ancestors' backgrounds blended over white; null behind an image. */
function backdrop(el) {
  const layers = [];
  for (let node = el; node; node = node.parentElement) {
    const style = getComputedStyle(node);
    if (style.backgroundImage !== "none" && !style.backgroundImage.startsWith("linear-gradient")) return null;
    const color = parseColor(style.backgroundColor);
    if (color && color.a > 0) { layers.push(color); if (color.a >= 1) break; }
  }
  let out = { r: 255, g: 255, b: 255 };
  for (const layer of layers.reverse()) out = { r: layer.r * layer.a + out.r * (1 - layer.a), g: layer.g * layer.a + out.g * (1 - layer.a), b: layer.b * layer.a + out.b * (1 - layer.a) };
  return out;
}

/** The WCAG contrast ratio of a (possibly translucent) text colour over an opaque background. */
function contrastRatio(fg, bg) {
  const blended = { r: fg.r * fg.a + bg.r * (1 - fg.a), g: fg.g * fg.a + bg.g * (1 - fg.a), b: fg.b * fg.a + bg.b * (1 - fg.a) };
  const [hi, lo] = [luminance(blended), luminance(bg)].sort((a, b) => b - a);
  return (hi + 0.05) / (lo + 0.05);
}

/** WCAG large text: 24px, or 18.66px bold. */
function largeText(style) {
  const size = Number.parseFloat(style.fontSize);
  return size >= 24 || (size >= 18.66 && Number(style.fontWeight) >= 700);
}

// R10 contrast: WCAG AA 4.5:1 for body text, 3:1 for large text; disabled controls are exempt (WCAG 1.4.3).
function contrast(add, texts) {
  let contrastHits = 0;
  const checked = new Set();
  for (const [, parent] of texts) {
    if (checked.has(parent) || contrastHits >= 3) continue;
    checked.add(parent);
    if (parent.closest("[disabled], [aria-disabled=true], .ft-print-root, .skip-link, .sr-only")) continue;
    const style = getComputedStyle(parent);
    const fg = parseColor(style.color);
    const bg = backdrop(parent);
    if (!fg || !bg) continue;
    const ratio = contrastRatio(fg, bg);
    if (ratio < (largeText(style) ? 3 : 4.5)) {
      contrastHits += 1;
      add("R10-contrast", "error", `${ratio.toFixed(2)}:1 ${JSON.stringify(parent.textContent.trim().slice(0, 30))} ${style.color} on rgb(${Math.round(bg.r)} ${Math.round(bg.g)} ${Math.round(bg.b)})`, parent);
    }
  }
}

// R11 one page heading, a main landmark, Korean as the document language.
function structure(add) {
  if (document.documentElement.lang !== "ko") add("R11-structure", "error", `html lang=${document.documentElement.lang}`);
  const h1s = [...document.querySelectorAll("h1")].filter(visible);
  if (h1s.length !== 1 && !document.querySelector("[role=dialog][aria-modal=true]")) add("R11-structure", "warn", `${h1s.length} visible h1`);
  if (!document.querySelector("main")) add("R11-structure", "error", "no <main>");
  if (!document.title.trim()) add("R11-structure", "error", "empty document title");
}

// R12 a modal dialog keeps focus inside itself.
function dialogFocus(add) {
  const modal = [...document.querySelectorAll("[role=dialog][aria-modal=true], [role=alertdialog], dialog[open]")].find(visible);
  if (modal && document.activeElement && !modal.contains(document.activeElement)) add("R12-dialog-focus", "error", `focus on ${describe(document.activeElement)} outside the open dialog`, modal);
}

function scan(options) {
  const findings = [];
  const add = (rule, severity, detail, el) => findings.push({ rule, severity, detail, where: el ? describe(el) : "" });
  const texts = visibleTexts();
  horizontalScroll(add);
  rawMath(add, texts);
  developerText(add, texts);
  unnamedControls(add);
  duplicateIds(add);
  imageAlt(add);
  if (options.touch) touchTargets(add);
  clippedText(add);
  tone(add, texts);
  contrast(add, texts);
  structure(add);
  dialogFocus(add);
  return findings;
}

/** Everything `scan` needs in the page. A function missing here fails the scan there with a ReferenceError, which
    every step then reports as an INSPECT warning. */
const IN_PAGE = [describe, visible, visibleTexts, clippedSideways, horizontalScroll, rawMath, developerText, labelledByText, labelsText, controlName,
  controlShown, unnamedControls, duplicateIds, imageAlt, isTouchTarget, hitArea, touchTargets, hidesOverflow, overflows, clippedText, tone, parseColor,
  luminance, backdrop, contrastRatio, largeText, contrast, structure, dialogFocus, scan];
const SCAN_SOURCE = `(options) => {\n${IN_PAGE.join("\n")}\nreturn scan(options);\n}`;

export async function inspect(page, { touch }) {
  return page.evaluate(`(${SCAN_SOURCE})(${JSON.stringify({ touch: Boolean(touch) })})`);
}
