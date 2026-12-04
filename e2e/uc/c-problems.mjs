// C. 문항 확인과 고치기 (docs/product/USE_CASES.md §3.C)
import { Failure } from "../lib/harness.mjs";
import { chooseFrame, confirmAll, generate, SAMPLE, startWorksheet } from "../lib/flows.mjs";
import { openProblem, progress, problemList as screenProblems, worksheetId } from "../lib/screen.mjs";

// ---- what the screen shows ---------------------------------------------------------------------------------------

/** The on-screen problems, each with whether it is the one open in the rail. */
const problemList = (t) => screenProblems(t, { current: true });
const numbers = async (t) => (await problemList(t)).map((item) => item.number);
const heading = (t) => t.page.evaluate(() => document.querySelector(".problem-review h2")?.textContent.trim() ?? "");
const gridShown = (t) => t.page.evaluate(() => Boolean(document.querySelector(".problem-grid")));
const checkedView = (t) => t.page.evaluate(() => [...document.querySelectorAll(".view-toolbar .segment input")].find((input) => input.checked)?.parentElement?.textContent.trim() ?? "");
const savedWorksheet = async (t) => (await t.api("GET", `/api/worksheets/${worksheetId(t)}`)).json;
/** The field a label names. A label wrapping its textarea also holds the textarea's text (React writes it as the
    default value), so the name is the label's own words, not its whole textContent as t.find would read it. */
async function control(t, label) {
  const handle = await t.page.evaluateHandle((name) => {
    const own = (el) => [...el.childNodes].filter((node) => node.nodeType === 3 || (node.nodeType === 1 && !node.matches("input, textarea, select, .field-hint")))
      .map((node) => node.textContent).join("").replace(/\s+/g, " ").trim();
    return [...document.querySelectorAll("label")].filter((el) => own(el) === name).map((el) => el.control)
      .find((el) => el && el.getBoundingClientRect().width > 0) ?? null;
  }, label);
  const element = handle.asElement();
  if (!element) throw new Failure(`no visible field labelled ${JSON.stringify(label)}`);
  return element;
}
/** Replaces a field's text the way t.fill does (select all, Backspace, type), then checks the field holds it. */
async function fillField(t, label, value) {
  const element = await control(t, label);
  await element.evaluate((el) => { el.focus(); el.select(); });
  await t.page.keyboard.press("Backspace");
  if (value) await element.type(value, { delay: 0 });
  await t.settle();
  const got = await element.evaluate((el) => el.value);
  if (got !== value) throw new Failure(`field ${JSON.stringify(label)} holds ${JSON.stringify(got)} after typing ${JSON.stringify(value)}`);
}
const field = control;
/** Logs where the keyboard focus is after an action whose focus the catalog does not pin (reported, not asserted). */
async function noteFocus(t, after) {
  const where = await t.page.evaluate(() => {
    const el = document.activeElement;
    return !el || el === document.body ? "<body>" : `${el.tagName.toLowerCase()} ${JSON.stringify((el.getAttribute("aria-label") || el.textContent || "").trim().slice(0, 40))}`;
  });
  console.log(`NOTE ${t.screen}: focus after ${after}: ${where}`);
}
const waitSaved = (t) => t.waitFor(async () => (await t.saveState()) === "저장됨", { message: "저장됨" });

/** Saves with the header button and waits for 저장됨. */
async function saveNow(t) {
  await t.click("저장");
  await waitSaved(t);
}

const TEXTS = ["방정식 2x + 3 = 11의 해를 구하시오.", "이차방정식 x^2 - 5x + 6 = 0의 두 근을 구하시오.", "이차함수 y=x^2-4x+3의 그래프의 꼭짓점을 구하시오."];
const CHOICES = "1. 방정식 2x + 3 = 11의 해는?\n① 2  ② 3  ③ 4  ④ 5  ⑤ 6\n\n2. 이차방정식 x^2 - 5x + 6 = 0의 두 근의 합은?\n① 1  ② 3  ③ 5  ④ 6  ⑤ 7\n";

export default [
  {
    id: "UC-C01",
    title: "문항을 하나씩 보며 확인하면 초점이 다음 문항으로 가고 진행 수가 늘어난다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      await t.step("문제지를 올린다", () => startWorksheet(t, SAMPLE.basic));
      await t.step("1번 문항을 연다", async () => {
        await openProblem(t, 1);
        await t.expect(await progress(t) === "0 / 3 확인", `progress 0 / 3 확인, got ${JSON.stringify(await progress(t))}`);
      });
      await t.step("확인하고 다음 문항으로 (1번)", async () => {
        await t.click("확인하고 다음 문항으로");
        await t.focusIs("2번 문제");
        await t.expect(await heading(t) === "2번 문제", `2번 is open, got ${JSON.stringify(await heading(t))}`);
        await t.expect(await progress(t) === "1 / 3 확인", `progress 1 / 3 확인, got ${JSON.stringify(await progress(t))}`);
        await t.expect(await t.has("1번 문항, 확인 완료", { roles: ".problem-rail .problem-item" }), "the rail marks 1번 확인 완료");
      });
      await t.step("확인하고 다음 문항으로 (2번)", async () => {
        await t.click("확인하고 다음 문항으로");
        await t.focusIs("3번 문제");
        await t.expect(await progress(t) === "2 / 3 확인", `progress 2 / 3 확인, got ${JSON.stringify(await progress(t))}`);
      });
      await t.step("마지막 문항은 확인 완료", async () => {
        await t.click("확인 완료");
        await t.see("원문과 비교해 확인했어요.");
        await t.expect(await progress(t) === "3 / 3 확인", `progress 3 / 3 확인, got ${JSON.stringify(await progress(t))}`);
        await t.focusNotLost();
      });
    },
  },
  {
    id: "UC-C02",
    title: "남은 문항을 한꺼번에 확인: 확인 대화상자가 뜨고, 닫기는 아무것도 바꾸지 않는다",
    screens: ["desktop-light", "phone-dark"],
    async run(t) {
      await t.step("문제지를 올린다", () => startWorksheet(t, SAMPLE.basic));
      await t.step("남은 3문항 모두 확인을 누른다", async () => {
        await t.click("남은 3문항 모두 확인");
        await t.see("남은 문항을 모두 확인할까요?");
        await t.see("3문항을 확인 완료로 표시해요");
        await t.focusIs("닫기");
      });
      await t.step("닫기를 누르면 그대로다", async () => {
        await t.click("닫기");
        await t.notSee("남은 문항을 모두 확인할까요?");
        await t.expect(await progress(t) === "0 / 3 확인", `still 0 / 3 확인, got ${JSON.stringify(await progress(t))}`);
        await t.expect(await t.has("남은 3문항 모두 확인"), "the button still offers 3 problems");
        await t.focusIs("남은 3문항 모두 확인");
      });
      await t.step("Esc로 닫아도 그대로다", async () => {
        await t.click("남은 3문항 모두 확인");
        await t.see("남은 문항을 모두 확인할까요?");
        await t.press("Escape");
        await t.notSee("남은 문항을 모두 확인할까요?");
        await t.expect(await progress(t) === "0 / 3 확인", `still 0 / 3 확인, got ${JSON.stringify(await progress(t))}`);
      });
      await t.step("모두 확인으로 표시한다", async () => {
        await t.click("남은 3문항 모두 확인");
        await t.click("모두 확인으로 표시");
        await t.expect(await progress(t) === "3 / 3 확인", `3 / 3 확인, got ${JSON.stringify(await progress(t))}`);
        await t.expect(!(await t.text()).includes("확인 필요"), "no problem left 확인 필요");
        await t.focusIs("해설지 양식 선택");
      });
    },
  },
  {
    id: "UC-C03",
    title: "문항 글을 고치면 수식 미리보기가 렌더되고, 저장 전·후 상태가 보인다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      const edited = "방정식 $2x+3=11$의 해를 구하시오.";
      await t.step("문제지를 올린다", () => startWorksheet(t, SAMPLE.basic));
      await t.step("1번 문항을 확인해 둔다", async () => {
        await openProblem(t, 1);
        await t.click("확인하고 다음 문항으로");
        await openProblem(t, 1);
        await t.see("원문과 비교해 확인했어요.");
      });
      await t.step("문제 글에 수식을 넣어 고친다", async () => {
        await fillField(t, "문제", edited);
        const preview = await t.page.evaluate(() => {
          const box = document.querySelector(".problem-preview");
          return box ? { katex: Boolean(box.querySelector(".katex")), text: box.textContent } : null;
        });
        await t.expect(preview?.katex, `the 미리보기 renders the formula with KaTeX, got ${JSON.stringify(preview)}`);
        await t.expect(!preview.text.includes("$"), "no dollar signs left in the preview");
        await t.expect((await t.saveState()) === "저장하지 않은 변경", `save state says unsaved, got ${JSON.stringify(await t.saveState())}`);
        await t.expect(await t.has("확인하고 다음 문항으로") || await t.has("확인 완료"), "the edited problem needs confirming again");
      });
      await t.step("$$ 수식과 한글 빈칸 상자가 든 글도 원문이 아니라 수식으로 보인다", async () => {
        // The two shapes that showed LaTeX source in recognised problems (QA 2027-09, 2026-11-17): a $$ block that
        // flipped every later $…$, and Hangul inside math that KaTeX's strict mode refused.
        await fillField(t, "문제", "다음 $$x^2-4=0$$ 의 해는 $\\boxed{(가)}$ 이다.\n① 1  ② 2");
        const preview = await t.page.evaluate(() => {
          const box = document.querySelector(".problem-preview");
          if (!box) return null;
          const shown = box.cloneNode(true);  // what the teacher reads: without KaTeX's clipped MathML copy of the TeX
          for (const hidden of shown.querySelectorAll(".katex-mathml")) hidden.remove();
          return { katex: box.querySelectorAll(".katex").length, code: box.querySelectorAll("code").length, text: shown.textContent };
        });
        await t.expect(preview?.katex === 2, `both formulas render with KaTeX, got ${JSON.stringify(preview)}`);
        await t.expect(preview.code === 0 && !preview.text.includes("$") && !preview.text.includes("boxed"), `no source text in the preview, got ${JSON.stringify(preview)}`);
        await t.expect(preview.text.includes("(가)"), `the Hangul of the blank is shown, got ${JSON.stringify(preview)}`);
        await fillField(t, "문제", edited);
      });
      await t.step("저장한다", async () => {
        await saveNow(t);
        const saved = await savedWorksheet(t);
        await t.expect(saved?.problems?.[0]?.text === edited, `server holds the edit, got ${JSON.stringify(saved?.problems?.[0]?.text)}`);
      });
    },
  },
  {
    id: "UC-C04",
    title: "문항을 추가·삭제하면 번호가 갱신되고, 삭제는 확인 후에만 된다",
    async run(t) {
      let afterSecondAdd = [];
      await t.step("문제지를 올린다", () => startWorksheet(t, SAMPLE.basic));
      await t.step("문항 추가", async () => {
        await t.click("문항 추가");
        await t.expect(await heading(t) === "4번 문제", `the new problem opens as 4번, got ${JSON.stringify(await heading(t))}`);
        await t.expect(JSON.stringify(await numbers(t)) === JSON.stringify(["1번", "2번", "3번", "4번"]), `list 1-4, got ${JSON.stringify(await numbers(t))}`);
        await t.expect(await progress(t) === "0 / 4 확인", `progress 0 / 4 확인, got ${JSON.stringify(await progress(t))}`);
        await t.see("문항 내용이 비어 있어요");
      });
      await t.step("2번 문항 삭제는 확인을 묻고, 닫기는 그대로 둔다", async () => {
        await openProblem(t, 2);
        await t.click("문항 삭제");
        await t.see("2번 문항을 삭제할까요?");
        await t.click("닫기");
        await t.notSee("2번 문항을 삭제할까요?");
        await t.expect((await numbers(t)).length === 4, "still 4 problems");
        await t.expect(await heading(t) === "2번 문제", "2번 stays open");
      });
      await t.step("확인하면 2번이 삭제된다", async () => {
        await t.click("문항 삭제");
        await t.see("2번 문항을 삭제할까요?");
        await t.click("문항 삭제", { roles: "dialog[open] button" });
        await t.notSee("2번 문항을 삭제할까요?");
        await noteFocus(t, "UC-C04 문항 삭제 confirmed");
        const list = await problemList(t);
        await t.expect(list.length === 3, `3 problems left, got ${JSON.stringify(list)}`);
        await t.expect(!list.some((item) => item.text.includes("두 근")), "the deleted problem's text is gone");
        await t.expect(await progress(t) === "0 / 3 확인", `progress 0 / 3 확인, got ${JSON.stringify(await progress(t))}`);
      });
      await t.step("문항을 하나 더 추가한다", async () => {
        await t.click("문항 추가");
        afterSecondAdd = await numbers(t);
        await t.expect(afterSecondAdd.length === 4, `4 problems, got ${JSON.stringify(afterSecondAdd)}`);
      });
      await t.step("번호가 겹치지 않고 차례대로다", async () => {
        await t.expect(new Set(afterSecondAdd).size === afterSecondAdd.length, `problem numbers must be unique after delete + add, got ${JSON.stringify(afterSecondAdd)}`);
        await t.expect(JSON.stringify(afterSecondAdd) === JSON.stringify(["1번", "2번", "3번", "4번"]), `numbers follow the list after delete + add, got ${JSON.stringify(afterSecondAdd)}`);
      });
    },
  },
  {
    id: "UC-C05",
    title: "문항 순서를 위·아래로 옮기면 번호와 목록에 반영된다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      let afterUp = [];
      await t.step("문제지를 올린다", () => startWorksheet(t, SAMPLE.basic));
      await t.step("2번 문항을 연다", () => openProblem(t, 2));
      await t.step("순서 위로", async () => {
        await t.click("순서 위로");
        afterUp = await problemList(t);
        await t.expect(afterUp[0]?.text === TEXTS[1] && afterUp[1]?.text === TEXTS[0], `the moved problem leads the list, got ${JSON.stringify(afterUp.map((item) => item.text))}`);
        await t.expect(afterUp[0]?.current, "the moved problem stays selected");
        await t.expect((await t.saveState()) === "저장하지 않은 변경", "the new order is an unsaved change");
        await t.focusIs("순서 위로");
      });
      await t.step("순서 아래로 하면 원래대로", async () => {
        await t.click("순서 아래로");
        const list = await problemList(t);
        await t.expect(JSON.stringify(list.map((item) => item.text)) === JSON.stringify(TEXTS), `back to the original order, got ${JSON.stringify(list.map((item) => item.text))}`);
        await t.expect((await t.saveState()) === "저장됨", `moving back is no unsaved change, got ${JSON.stringify(await t.saveState())}`);
      });
      await t.step("옮긴 뒤 번호가 새 순서를 따랐다", async () => {
        const got = afterUp.map((item) => item.number);
        await t.expect(JSON.stringify(got) === JSON.stringify(["1번", "2번", "3번"]),
          `after moving 2번 up the list should read 1번 2번 3번 (the move reflected in the numbers), got ${JSON.stringify(got)}`);
      });
    },
  },
  {
    id: "UC-C06",
    title: "선지를 고쳐도 선지 번호가 유지되고, 빈 선지는 알려 준다",
    async run(t) {
      const edited = "방정식 2x + 3 = 11의 해는?\n① 2  ② 3  ③ 7  ④ 5  ⑤ 6";
      const emptied = "방정식 2x + 3 = 11의 해는?\n① 2  ② 3  ③   ④ 5  ⑤ 6";
      await t.step("선지가 있는 문제지를 올린다", async () => {
        await t.openApp();
        await t.uploadText("c06-객관식.txt", CHOICES);
        const list = await problemList(t);
        await t.expect(list.length === 2, `2 problems, got ${JSON.stringify(list)}`);
        await t.expect(/①\s*2\s+②\s*3\s+③\s*4\s+④\s*5\s+⑤\s*6/.test(list[0].text), `problem 1 keeps its choices ①-⑤, got ${JSON.stringify(list[0].text)}`);
      });
      await t.step("1번의 ③ 선지 값을 고친다", async () => {
        await openProblem(t, 1);
        await fillField(t, "문제", edited);
        await saveNow(t);
        const saved = await savedWorksheet(t);
        await t.expect(saved?.problems?.[0]?.text === edited, `server holds the edited choices, got ${JSON.stringify(saved?.problems?.[0]?.text)}`);
      });
      await t.step("선지 번호가 그대로 보인다", async () => {
        await t.click("전체", { roles: "input[type=radio]" });
        const list = await problemList(t);
        await t.expect(/①\s*2\s+②\s*3\s+③\s*7\s+④\s*5\s+⑤\s*6/.test(list[0].text), `choices keep ①-⑤ with the new ③, got ${JSON.stringify(list[0].text)}`);
      });
      await t.step("③ 선지를 비우면 빈 선지라고 알려 준다", async () => {
        await openProblem(t, 1);
        await fillField(t, "문제", emptied);
        await t.see(/빈 선지|선지.{0,12}비어|선지.{0,12}채워/, { timeout: 3000 });
      });
    },
  },
  {
    id: "UC-C07",
    title: "문항별 풀이 메모를 저장하고, 해설이 있는 문항은 '문항 고치기' 확인 뒤에만 고친다",
    async run(t) {
      const memo = "이항할 때 부호가 바뀌는 이유를 짚어 주세요.";
      const memo2 = "검산하는 방법도 한 줄 넣어 주세요.";
      await t.step("문제지를 올린다", () => startWorksheet(t, SAMPLE.basic));
      await t.step("1번에 풀이 메모를 단다", async () => {
        await openProblem(t, 1);
        await fillField(t, "꼭 넣었으면 하는 설명", memo);
        await t.expect((await t.saveState()) === "저장하지 않은 변경", "the memo is an unsaved change");
        await saveNow(t);
        const saved = await savedWorksheet(t);
        await t.expect(saved?.problems?.[0]?.memo === memo, `server holds the memo, got ${JSON.stringify(saved?.problems?.[0]?.memo)}`);
        await t.click("전체", { roles: "input[type=radio]" });
        await t.see("풀이 메모 있음");
      });
      await t.step("확인하고 해설을 만든다", async () => {
        await confirmAll(t);
        await chooseFrame(t);
        await generate(t);
        await t.see("해설을 만들었어요");
      });
      await t.step("문항 확인으로 돌아가면 해설 있는 문항의 메모는 잠겨 있다", async () => {
        await t.click("문항 확인", { partial: true, roles: ".stage-nav button" });
        await openProblem(t, 1);
        await t.see("해설이 있는 문항이에요");
        const disabled = await (await field(t, "꼭 넣었으면 하는 설명")).evaluate((el) => el.disabled);
        await t.expect(disabled, "the memo field is locked while the problem has an explanation");
        await t.expect(await t.has("문항 고치기"), "a 문항 고치기 button");
      });
      await t.step("문항 고치기 → 닫기는 그대로 둔다", async () => {
        await t.click("문항 고치기");
        await t.see("해설을 지우고 문항을 고칠까요?");
        await t.click("닫기");
        await t.notSee("해설을 지우고 문항을 고칠까요?");
        await t.expect(await (await field(t, "꼭 넣었으면 하는 설명")).evaluate((el) => el.disabled), "still locked after 닫기");
        await t.focusIs("문항 고치기");
      });
      await t.step("해설 지우고 고치기 뒤에 메모를 고치고 저장한다", async () => {
        await t.click("문항 고치기");
        await t.click("해설 지우고 고치기");
        await noteFocus(t, "UC-C07 해설 지우고 고치기");
        await t.expect(!(await (await field(t, "꼭 넣었으면 하는 설명")).evaluate((el) => el.disabled)), "the memo field opens");
        await fillField(t, "꼭 넣었으면 하는 설명", memo2);
        await saveNow(t);
        const saved = await savedWorksheet(t);
        await t.expect(saved?.problems?.[0]?.memo === memo2, `server holds the new memo, got ${JSON.stringify(saved?.problems?.[0]?.memo)}`);
        await t.expect(saved?.problems?.[0]?.solution === null, "the problem's explanation was cleared by the edit");
        await t.expect(saved?.problems?.[1]?.solution, "the other problems keep their explanations");
      });
    },
  },
  {
    id: "UC-C08",
    title: "전체/하나씩 보기를 바꿔도 고른 문항이 유지되고, 키보드로도 바꾼다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      await t.step("문제지를 올린다", async () => {
        await startWorksheet(t, SAMPLE.basic);
        await t.expect(await gridShown(t), "the first view is 전체");
      });
      await t.step("2번 문항을 연다", async () => {
        await openProblem(t, 2);
        await t.expect(await checkedView(t) === "하나씩", `하나씩 is the chosen view, got ${JSON.stringify(await checkedView(t))}`);
      });
      await t.step("전체로 바꾼다", async () => {
        await t.click("전체", { roles: "input[type=radio]" });
        await t.expect(await gridShown(t), "the grid of all problems");
        await t.expect(await checkedView(t) === "전체", "전체 is chosen");
      });
      await t.step("하나씩으로 돌아오면 2번이 그대로 열려 있다", async () => {
        await t.click("하나씩", { roles: "input[type=radio]" });
        await t.expect(await heading(t) === "2번 문제", `2번 stays selected, got ${JSON.stringify(await heading(t))}`);
      });
      await t.step("키보드 화살표로 전체·하나씩을 오간다", async () => {
        await (await t.find("하나씩", { roles: "input[type=radio]" })).focus();
        await t.press("ArrowLeft");
        await t.expect(await gridShown(t), "ArrowLeft switches to 전체");
        await t.focusIs("전체");
        await t.press("ArrowRight");
        await t.expect(!(await gridShown(t)), "ArrowRight switches back to 하나씩");
        await t.expect(await heading(t) === "2번 문제", `2번 still selected, got ${JSON.stringify(await heading(t))}`);
        await t.focusIs("하나씩");
      });
    },
  },
  {
    id: "UC-C09",
    title: "해설지 제목을 바꾸면 목록·탭 제목에 반영되고, 빈 제목은 받지 않는다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      const renamed = "중2 일차방정식 복습";
      let before = "";
      await t.step("문제지를 올린다", async () => {
        await startWorksheet(t, SAMPLE.basic);
        before = await t.page.evaluate(() => document.querySelector("h1 .title-button")?.textContent.trim() ?? "");
        await t.expect(before, "the worksheet has a title");
      });
      await t.step("제목을 눌러 고친다", async () => {
        await t.click(before, { roles: "h1 button" });
        await t.focusIs("해설지 제목");
        await t.fill("해설지 제목", renamed);
        await t.press("Enter");
        await waitSaved(t);
        await t.expect(await t.page.evaluate(() => document.querySelector("h1 .title-button")?.textContent.trim()) === renamed, "the header shows the new title");
        await t.focusIs(renamed);
      });
      await t.step("목록과 탭 제목에 반영된다", async () => {
        const list = await t.page.evaluate(() => [...document.querySelectorAll(".saved-work .saved-item strong")].map((el) => el.textContent.trim()));
        await t.expect(list.includes(renamed) && !list.includes(before), `내 해설지 lists the new title, got ${JSON.stringify(list)}`);
        await t.expect(await t.page.title() === `${renamed} - ForTeachers`, `tab title, got ${JSON.stringify(await t.page.title())}`);
        await t.expect((await savedWorksheet(t))?.title === renamed, "server holds the new title");
      });
      await t.step("빈 제목은 받지 않는다", async () => {
        await t.click(renamed, { roles: "h1 button" });
        await t.fill("해설지 제목", "");
        await t.press("Enter");
        await t.expect(await t.page.evaluate(() => document.querySelector("h1 .title-button")?.textContent.trim()) === renamed, "the empty title is refused; the old title stays");
        await t.expect(await t.page.title() === `${renamed} - ForTeachers`, "the tab title stays");
        await t.expect((await savedWorksheet(t))?.title === renamed, "server keeps the title");
        await t.expect((await t.saveState()) === "저장됨", "no unsaved change from the refused title");
      });
    },
  },
  {
    id: "UC-C10",
    title: "저장하지 않고 다른 해설지·내 데이터으로 가려 하면 저장 안내로 초점이 가고, 저장 후에는 이동한다; 열어 둔 탭에 새 버전이 나오면 저장하고 새로고침한다",
    async run(t) {
      let first = "";
      let second = "";
      await t.step("문제지를 올린다", async () => {
        await startWorksheet(t, SAMPLE.basic);
        first = worksheetId(t);
      });
      await t.step("새 해설지를 하나 더 만든다", async () => {
        // 새 해설지 만들기 shows the start choices; the second worksheet exists once a file is chosen.
        await t.click("새 해설지 만들기");
        await t.uploadText("second.txt", SAMPLE.single);
        await t.waitFor(() => worksheetId(t) && worksheetId(t) !== first, { message: "the second worksheet to open" });
        second = worksheetId(t);
      });
      await t.step("처음 해설지를 다시 열어 고친다(저장 안 함)", async () => {
        await t.click("3문항", { partial: true, roles: ".saved-item" });
        await t.waitFor(() => worksheetId(t) === first, { message: "the first worksheet to open" });
        await openProblem(t, 1);
        await fillField(t, "꼭 넣었으면 하는 설명", "부호를 짚어 주세요.");
        await t.expect((await t.saveState()) === "저장하지 않은 변경", "an unsaved change");
      });
      await t.step("다른 해설지를 누르면 저장 안내로 초점이 간다", async () => {
        await t.click("1문항", { partial: true, roles: ".saved-item" });
        await t.see("다른 작업을 열기 전에 현재 수정 내용을 저장해 주세요.");
        await t.focusIs("저장해 주세요");
        await t.expect(worksheetId(t) === first, "still on the first worksheet");
        await t.expect((await t.saveState()) === "저장하지 않은 변경", "the edit is still there");
      });
      await t.step("안내를 닫는다", async () => {
        await t.click("닫기");
        await t.notSee("다른 작업을 열기 전에");
        await t.focusNotLost();
      });
      await t.step("내 데이터을 눌러도 저장 안내로 초점이 간다", async () => {
        await t.click("내 데이터");
        await t.see("다른 작업을 열기 전에 현재 수정 내용을 저장해 주세요.");
        await t.focusIs("저장해 주세요");
        await t.expect(await t.url() !== "/account", `still in the workspace, at ${await t.url()}`);
      });
      await t.step("저장하면 다른 해설지로 간다", async () => {
        await saveNow(t);
        await t.notSee("다른 작업을 열기 전에");
        await t.click("1문항", { partial: true, roles: ".saved-item" });
        await t.waitFor(() => worksheetId(t) === second, { message: "the second worksheet to open" });
        await t.expect((await savedWorksheet(t))?.problems?.length === 1, "the second (one-problem) worksheet is open");
      });
      await t.step("내 데이터으로 간다", async () => {
        await t.click("내 데이터");
        await t.waitFor(async () => (await t.url()) === "/account", { message: "/account" });
        await t.see("내 데이터 내려받기");
      });
      await t.step("처음 해설지로 돌아가 또 고친다(저장 안 함)", async () => {
        await t.click("3문항", { partial: true, roles: ".saved-item" });
        await t.waitFor(() => worksheetId(t) === first, { message: "the first worksheet to open" });
        await openProblem(t, 2);
        await fillField(t, "꼭 넣었으면 하는 설명", "근의 공식을 쓰는 이유부터.");
        await t.expect((await t.saveState()) === "저장하지 않은 변경", "an unsaved change");
      });
      await t.step("열어 둔 사이 새 버전이 나오면 한 줄 알림이 뜨고 저장하고 새로고침을 권한다", async () => {
        // A deploy happened while this tab stayed open: the server now serves another build id in version.json.
        // The app asks for it when the tab comes back into view (src/version.ts).
        await t.page.setRequestInterception(true);
        t.page.on("request", (request) => {
          if (/\/version\.json(\?|$)/.test(request.url())) request.respond({ status: 200, contentType: "application/json", body: JSON.stringify({ buildId: "e2e-next-build" }) });
          else request.continue();
        });
        await t.page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
        await t.see("새 버전이 나왔어요.");
        await t.expect(await t.has("저장하고 새로고침"), "with unsaved edits the button saves first");
        const notice = await t.page.evaluate(() => {
          const el = document.querySelector(".notice.info");
          return el ? { role: el.getAttribute("role"), dialog: Boolean(el.closest("[role=dialog], [role=alertdialog]")) } : null;
        });
        await t.expect(notice?.role === "status" && !notice.dialog, "a polite status line, not a modal");
        await t.expect(worksheetId(t) === first && (await t.saveState()) === "저장하지 않은 변경", "nothing happened by itself");
      });
      await t.step("저장하고 새로고침: 고친 내용이 먼저 저장된 뒤에 새로고침되고, 같은 해설지가 다시 열린다", async () => {
        const order = [];
        t.page.on("request", (request) => {
          if (request.method() === "PATCH" && request.url().includes("/api/worksheets/")) order.push("save");
          if (request.isNavigationRequest() && request.frame() === t.page.mainFrame()) order.push("reload");
        });
        await t.page.evaluate(() => { window.__beforeReload = true; });
        const navigation = t.page.waitForNavigation({ waitUntil: "domcontentloaded", timeout: 15_000 });
        const button = await t.find("저장하고 새로고침");
        await button.click();
        await navigation;
        // Requests the reload cut never finish; the reloaded page starts a clean count.
        t.inflight.clear();
        await t.settle();
        await t.expect(order.join(",").startsWith("save,reload"), `the save went out before the reload (${order.join(",")})`);
        await t.expect(await t.page.evaluate(() => window.__beforeReload === undefined), "the page reloaded");
        await t.waitFor(() => worksheetId(t) === first, { message: "the same worksheet to reopen" });
        await t.see("문항 확인");
        await t.waitFor(async () => (await savedWorksheet(t))?.problems?.[1]?.memo === "근의 공식을 쓰는 이유부터.", { message: "the memo saved before the reload" });
        await t.expect((await t.saveState()) === "저장됨", "nothing left unsaved");
        await t.notSee("새 버전이 나왔어요.");
      });
    },
  },
  {
    id: "UC-C11",
    title: "Cmd/Ctrl+S로 저장하면 브라우저 저장 대화상자 대신 앱이 저장한다",
    async run(t) {
      const watchSaveKey = () => t.page.evaluate(() => {
        window.__saveKey = null;
        // Bubbling to window runs after the app's document listener, so defaultPrevented tells whether it took the key.
        const listen = (event) => {
          if (event.key.toLowerCase() !== "s" || !(event.metaKey || event.ctrlKey)) return;
          window.__saveKey = { prevented: event.defaultPrevented };
          window.removeEventListener("keydown", listen);
        };
        window.addEventListener("keydown", listen);
      });
      let focusAfterSave = null;
      const focused = () => t.page.evaluate(() => {
        const el = document.activeElement;
        if (!el || el === document.body) return "<body>";
        const label = el.closest("label") ? [...el.closest("label").childNodes].filter((node) => node.nodeType === 3).map((node) => node.textContent).join("").trim() : "";
        return `${el.tagName} ${label || el.getAttribute("aria-label") || ""}`.trim();
      });
      const chord = async (modifier) => {
        await t.page.keyboard.down(modifier);
        await t.page.keyboard.press("KeyS");
        await t.page.keyboard.up(modifier);
        await t.settle();
      };
      await t.step("문제지를 올린다", () => startWorksheet(t, SAMPLE.basic));
      await t.step("1번 문제 글을 고친다", async () => {
        await openProblem(t, 1);
        await fillField(t, "문제", "방정식 2x + 5 = 11의 해를 구하시오.");
        await t.expect((await t.saveState()) === "저장하지 않은 변경", "an unsaved change");
      });
      await t.step("글 칸에서 Ctrl+S를 누른다", async () => {
        const revision = (await savedWorksheet(t))?.revision;
        await watchSaveKey();
        await chord("Control");
        await waitSaved(t);
        const key = await t.page.evaluate(() => window.__saveKey);
        await t.expect(key?.prevented === true, `the browser's own save is suppressed, got ${JSON.stringify(key)}`);
        const saved = await savedWorksheet(t);
        await t.expect(saved?.revision > revision && saved?.problems?.[0]?.text === "방정식 2x + 5 = 11의 해를 구하시오.", `the app saved a new revision with the edit, got r${saved?.revision} ${JSON.stringify(saved?.problems?.[0]?.text)}`);
        focusAfterSave = await focused();
      });
      await t.step("다시 고치고 Cmd+S를 누른다", async () => {
        await fillField(t, "문제", "방정식 2x + 7 = 11의 해를 구하시오.");
        await watchSaveKey();
        await chord("Meta");
        await waitSaved(t);
        const key = await t.page.evaluate(() => window.__saveKey);
        await t.expect(key?.prevented === true, `the browser's own save is suppressed, got ${JSON.stringify(key)}`);
        await t.expect((await savedWorksheet(t))?.problems?.[0]?.text === "방정식 2x + 7 = 11의 해를 구하시오.", "the app saved the edit");
      });
      await t.step("단축키로 저장한 뒤에도 커서가 글 칸에 남아 있다", async () => {
        await t.expect(focusAfterSave === "TEXTAREA 문제", `the shortcut saves without leaving the field being typed in; after Ctrl+S focus was on ${JSON.stringify(focusAfterSave)}`);
      });
    },
  },
];
