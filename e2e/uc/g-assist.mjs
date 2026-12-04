// G. AI 수정 제안 (docs/product/USE_CASES.md §3.G)
import { drafted, savedNow } from "../lib/flows.mjs";
import { headStatus, isDisabled, stepText } from "../lib/screen.mjs";

const OPEN = "풀이 2 AI에게 고쳐 달라고 하기";
const ORIGINAL = "상수항을 이항하면";

const panelOpen = (t) => t.page.evaluate(() => Boolean(document.querySelector(".block-assist")));
const expanded = (t, name) => t.find(name).then((el) => el.evaluate((node) => node.getAttribute("aria-expanded")));
const instruction = (t) => t.page.evaluate(() => document.querySelector(".block-assist textarea")?.value ?? null);

/** The panel's box lies wholly inside the viewport. */
async function panelOnScreen(t) {
  const box = await t.page.evaluate(() => {
    const el = document.querySelector(".block-assist");
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { top: r.top, left: r.left, bottom: r.bottom, right: r.right, vw: window.innerWidth, vh: window.innerHeight };
  });
  await t.expect(box, "the AI panel is open");
  const inside = box.top >= -0.5 && box.left >= -0.5 && box.bottom <= box.vh + 0.5 && box.right <= box.vw + 0.5;
  await t.expect(inside, `the AI panel fits the screen (${JSON.stringify(box)})`);
}

/** Opens the panel on 풀이 2, asks with `text`, and waits for the proposal. */
async function propose(t, text) {
  await t.click(OPEN);
  await t.fill("지시문", text, { roles: ".block-assist textarea" });
  await t.click("제안 받기");
  await t.waitFor(async () => (await t.text()).includes(`(요청: ${text.slice(0, 20)})`), { message: "the AI proposal" });
}

export default [
  {
    id: "UC-G01",
    title: "블록을 AI에게 고쳐 달라고 한다: 패널이 화면 안, 지시 칸에 초점, 빠른 지시 칩",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      await t.step("해설 초안을 만든다", () => drafted(t));
      await t.step("풀이 2의 AI 버튼을 누른다", async () => {
        await t.click(OPEN);
        await panelOnScreen(t);
        await t.focusIs("지시문");
        await t.expect((await expanded(t, OPEN)) === "true", "the button says the panel is open");
        for (const chip of ["더 쉽게", "더 짧게", "이유를 더 자세히"]) await t.expect(await t.has(chip), `quick instruction ${chip} is offered`);
        await t.expect(await isDisabled(t, "제안 받기"), "nothing to ask before an instruction");
      });
      await t.step("빠른 지시 칩을 고른다", async () => {
        await t.click("더 쉽게");
        await t.expect((await instruction(t)) === "더 쉽게", `the chip fills the field (got ${JSON.stringify(await instruction(t))})`);
        await t.expect(!(await isDisabled(t, "제안 받기")), "제안 받기 is available");
      });
      await t.step("제안을 받아도 패널이 화면 안에 있다", async () => {
        await t.click("제안 받기");
        await t.waitFor(async () => (await t.text()).includes("(요청: 더 쉽게)"), { message: "the AI proposal" });
        await t.see("AI 제안");
        await panelOnScreen(t);
        await t.expect(await t.has("제안 적용"), "the proposal can be applied");
      });
    },
  },
  {
    id: "UC-G02",
    title: "제안을 적용한다: 비교는 렌더된 수식으로, 적용하면 승인이 풀린다",
    screens: ["desktop-light"],
    async run(t) {
      await t.step("해설 초안을 만든다", () => drafted(t));
      await t.step("1번을 승인하고 저장한다", async () => {
        await t.click("확인하고 이 문항 승인");
        await t.see("승인했어요");
        await savedNow(t);
      });
      await t.step("풀이 2에 AI 제안을 받는다", async () => {
        await propose(t, "중학생이 이해하기 쉽게");
        const compare = await t.page.evaluate(() => [...document.querySelectorAll(".block-assist .compare-pane")].map((pane) => ({
          label: pane.querySelector(".compare-label")?.textContent ?? "",
          katex: pane.querySelectorAll(".katex").length,
          marked: pane.querySelectorAll("mark.changed").length,
          raw: /\$/.test(pane.querySelector(".compare-body")?.innerText ?? ""),
        })));
        await t.expect(compare.length === 2, `two panes, 지금 and AI 제안 (got ${JSON.stringify(compare)})`);
        await t.expect(compare.every((pane) => pane.katex > 0 && !pane.raw), `both panes render the formula (${JSON.stringify(compare)})`);
        await t.expect(compare[1].marked > 0, "the changed words are marked");
      });
      await t.step("제안 적용을 누른다", async () => {
        await t.click("제안 적용");
        await t.expect(!(await panelOpen(t)), "the panel closes");
        const body = await stepText(t, 2);
        await t.expect(body?.includes("(요청: 중학생이 이해하기 쉽게)"), `step 2 takes the proposal (got ${JSON.stringify(body)})`);
        await t.focusIs(OPEN);
      });
      await t.step("승인이 풀리고 저장 전 상태가 보인다", async () => {
        await t.notSee("승인했어요");
        await t.expect((await headStatus(t)) === "검토할 초안", `header status is ${JSON.stringify(await headStatus(t))}`);
        await t.see("저장하지 않은 변경");
        await t.see("고친 내용을 먼저 저장한 뒤 승인해 주세요.");
        await savedNow(t);
        await t.expect((await stepText(t, 2))?.includes("(요청: 중학생이 이해하기 쉽게)"), "the applied text stays after saving");
      });
    },
  },
  {
    id: "UC-G03",
    title: "제안을 거절한다: 원래 글이 남고 초점이 열었던 버튼으로 돌아간다",
    screens: ["desktop-light"],
    async run(t) {
      await t.step("해설 초안을 만든다", () => drafted(t));
      await t.step("풀이 2에 AI 제안을 받는다", () => propose(t, "더 짧게"));
      await t.step("거절을 누른다", async () => {
        await t.click("거절");
        await t.notSee("(요청: 더 짧게)");
        const body = await stepText(t, 2);
        await t.expect(body?.includes(ORIGINAL), `step 2 keeps the original (got ${JSON.stringify(body)})`);
        await t.notSee("저장하지 않은 변경");
        await t.focusNotLost();
      });
      await t.step("패널을 닫으면 초점이 열었던 버튼으로 간다", async () => {
        if (await panelOpen(t)) await t.click("AI 제안 닫기");
        await t.expect(!(await panelOpen(t)), "the panel is closed");
        await t.focusIs(OPEN);
        await t.expect((await stepText(t, 2))?.includes(ORIGINAL), "step 2 is unchanged");
      });
    },
  },
  {
    id: "UC-G04",
    title: "저장 안 한 채 제안을 받으려 한다: 먼저 저장하라는 이유가 보인다",
    screens: ["desktop-light"],
    async run(t) {
      await t.step("해설 초안을 만든다", () => drafted(t));
      await t.step("풀이 1을 고치고 저장하지 않는다", async () => {
        await t.click("풀이 1 고치기");
        await t.fill("설명", "문제의 조건을 등식으로 쓴다.", { partial: true });
        await t.click("완료");
        await t.see("저장하지 않은 변경");
      });
      await t.step("풀이 2의 AI 버튼을 누른다", async () => {
        await t.click(OPEN);
        await t.see("저장한 뒤 AI 제안을 받을 수 있어요.");
        await t.expect(await isDisabled(t, "지시문", { roles: ".block-assist textarea" }), "the instruction field waits for the save");
        await t.expect(await isDisabled(t, "더 쉽게"), "the quick instructions wait for the save");
        await t.expect(await isDisabled(t, "제안 받기"), "제안 받기 waits for the save");
        await t.focusIs("AI 제안 닫기");
      });
      await t.step("패널을 닫고 저장한다", async () => {
        await t.click("AI 제안 닫기");
        await t.expect(!(await panelOpen(t)), "the panel is closed");
        await t.focusIs(OPEN);
        await savedNow(t);
      });
      await t.step("저장한 뒤에는 제안을 받을 수 있다", async () => {
        await t.click(OPEN);
        await t.notSee("저장한 뒤 AI 제안을 받을 수 있어요.");
        await t.focusIs("지시문");
        await t.click("더 쉽게");
        await t.click("제안 받기");
        await t.waitFor(async () => (await t.text()).includes("(요청: 더 쉽게)"), { message: "the AI proposal" });
      });
    },
  },
  {
    id: "UC-G05",
    title: "Esc로 패널을 닫는다: 패널만 닫히고 초점이 돌아간다",
    screens: ["desktop-light"],
    async run(t) {
      await t.step("해설 초안을 만든다", () => drafted(t));
      // 풀이 1's editor is left open but untouched: a typed change would (rightly) make AI wait for a save (UC-G04).
      await t.step("풀이 1 편집을 열어 둔 채 풀이 2의 AI 패널을 연다", async () => {
        await t.click("풀이 1 고치기");
        await t.see("풀이 1 편집");
        await t.click(OPEN);
        await t.focusIs("지시문");
        await t.fill("지시문", "두 문장으로", { roles: ".block-assist textarea" });
      });
      await t.step("Esc를 누른다", async () => {
        await t.press("Escape");
        await t.expect(!(await panelOpen(t)), "the AI panel is closed");
        await t.focusIs(OPEN);
        await t.expect((await expanded(t, OPEN)) === "false", "the button says the panel is closed");
        await t.see("풀이 1 편집");
        const kept = await t.page.evaluate(() => document.querySelector(".solution-block.editing textarea.grow-field")?.value ?? null);
        await t.expect(kept === "문제의 조건을 그대로 식으로 옮긴다.", `the other block's edit stays open with its text (got ${JSON.stringify(kept)})`);
        await t.see("해설 편집");
        await t.notSee("저장하지 않은 변경");
      });
    },
  },
];
