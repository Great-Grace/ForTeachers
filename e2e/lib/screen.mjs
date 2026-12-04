// What the screen shows right now, read the same way by every use case, and the soft checks several of them share.
// Actions that walk through the app live in flows.mjs; the header's save state is t.saveState().

// ---- the workspace header and address ------------------------------------------------------------------------------

/** The worksheet the address names, or null. */
export const worksheetId = (t) => new URL(t.page.url()).searchParams.get("worksheet");

/** The open worksheet as the server holds it; fails when the server does not answer 200. */
export async function savedWorksheet(t) {
  const response = await t.api("GET", `/api/worksheets/${encodeURIComponent(worksheetId(t))}`);
  if (response.status !== 200) throw new Error(`GET worksheet answered ${response.status}`);
  return response.json?.worksheet ?? response.json;
}

// ---- 문항 확인 ------------------------------------------------------------------------------------------------------

/** The problem numbers and texts in on-screen order: tiles in 전체, the rail in 하나씩. `current: true` also says
    which rail item is the open one (always false for tiles). */
export async function problemList(t, { current = false } = {}) {
  const list = await t.page.evaluate(() => {
    const tiles = [...document.querySelectorAll(".problem-grid .problem-tile")];
    if (tiles.length) return tiles.map((tile) => ({ number: tile.querySelector(".problem-number")?.textContent.trim() ?? "", text: tile.querySelector("p")?.textContent.replace(/\s+/g, " ").trim() ?? "", current: false }));
    return [...document.querySelectorAll(".problem-rail .problem-item")].map((item) => ({
      number: item.querySelector(".problem-item-heading")?.textContent.trim() ?? "",
      text: item.querySelector(".problem-item-text")?.textContent.replace(/\s+/g, " ").trim() ?? "",
      current: item.getAttribute("aria-current") === "true",
    }));
  });
  return current ? list : list.map(({ number, text }) => ({ number, text }));
}

/** The line beside the page title on 문항 확인 (how many problems are confirmed). */
export const progress = (t) => t.page.evaluate(() => document.querySelector(".page-title-meta")?.textContent.trim() ?? "");

/** Opens problem `number` for review from either view, the way a teacher taps it. */
export async function openProblem(t, number) {
  const handle = await t.page.evaluateHandle((n) => {
    const tile = [...document.querySelectorAll(".problem-grid .problem-tile")].find((el) => el.querySelector(".problem-number")?.textContent.trim() === `${n}번`);
    return tile ?? [...document.querySelectorAll(".problem-rail .problem-item")].find((el) => (el.getAttribute("aria-label") ?? "").startsWith(`${n}번 문항`)) ?? null;
  }, String(number));
  const element = handle.asElement();
  await t.expect(element, `problem ${number} is not on screen`);
  await (t.touch ? element.tap() : element.click());
  await t.settle();
  await t.see(`${number}번 문제`);
}

// ---- 해설 편집 ------------------------------------------------------------------------------------------------------

/** Text of the n-th step block (1-based) in the editor, or null when there is none. */
export const stepText = (t, n) => t.page.evaluate((n) => {
  const el = document.querySelectorAll(".solution-editor .solution-block.block-step")[n - 1];
  return el ? el.textContent.replace(/\s+/g, " ") : null;
}, n);

/** The status badge in the explanation header (검토할 초안 / 승인됨). */
export const headStatus = (t) => t.page.evaluate(() => document.querySelector(".solution-head .status-badge")?.textContent.trim() ?? "");

/** Whether the control with this name is off (disabled or aria-disabled). */
export const isDisabled = async (t, name, options = {}) => (await t.find(name, options)).evaluate((el) => el.disabled === true || el.getAttribute("aria-disabled") === "true");

// ---- soft checks ---------------------------------------------------------------------------------------------------

/** A check that records a failing finding on the running step without stopping the use case, so the steps after it
    still run and report (the harness has no soft expectation of its own). */
export function soft(t, ok, detail) {
  if (!ok) t.steps.at(-1).findings.push({ rule: "CHECK", severity: "error", detail, where: "" });
}

/** Keyboard focus must not fall to <body> after an action (DESIGN.md 8; 15: "저장 keeps focus"). */
export async function focusKept(t) {
  const lost = await t.page.evaluate(() => !document.activeElement || document.activeElement === document.body);
  soft(t, !lost, "keyboard focus fell back to the page body");
}
