// D. 양식·대상·깊이 (docs/product/USE_CASES.md §3.D)
import { confirmAll, drafted, generate, SAMPLE, save, startWorksheet } from "../lib/flows.mjs";
import { savedWorksheet } from "../lib/screen.mjs";

// ---- what the frame stage shows ---------------------------------------------------------------------------

const audienceField = (t) => t.find("해설 대상", { partial: true, roles: "select" });

/** Picks an audience the way a teacher does: focus the field, choose the option. */
async function pickAudience(t, label) {
  const select = await audienceField(t);
  const value = await select.evaluate((el, wanted) => [...el.options].find((option) => option.textContent.trim() === wanted)?.value ?? "", label);
  if (!value) throw new Error(`audience ${label} not offered`);
  await select.focus();
  await select.select(value);
  await t.settle();
}

async function shownAudience(t) {
  const select = await audienceField(t);
  return select.evaluate((el) => el.selectedOptions[0]?.textContent.trim() ?? "");
}

/** The frame cards: which radio is checked and which card is drawn as selected (they must agree). */
function frameState(t) {
  return t.page.evaluate(() => {
    const name = (el) => el.closest("label")?.querySelector("strong")?.textContent.trim() ?? "";
    return {
      checked: [...document.querySelectorAll(".frame-cards input[type=radio]")].filter((input) => input.checked).map(name),
      drawn: [...document.querySelectorAll(".frame-cards label.frame-option.selected")].map((label) => label.querySelector("strong")?.textContent.trim() ?? ""),
    };
  });
}

async function expectFrame(t, frame) {
  const state = await frameState(t);
  await t.expect(state.checked.length === 1 && state.checked[0] === frame && state.drawn.length === 1 && state.drawn[0] === frame,
    `frame ${frame} is the one selected (checked ${JSON.stringify(state.checked)}, drawn ${JSON.stringify(state.drawn)})`);
}

const pickFrame = (t, frame) => t.click(frame, { partial: true, roles: "label.frame-option" });

/** The stage's primary action (해설 만들기 / 남은 N문항 해설 만들기 / 해설 편집으로). */
async function footerAction(t) {
  return t.page.evaluate(() => {
    const button = document.querySelector(".frame-section .stage-footer .button.primary");
    return button ? { text: button.textContent.trim(), disabled: button.disabled } : null;
  });
}

const openFrameStage = (t) => t.click("해설지 양식", { partial: true, roles: ".stage-nav button" });

// ---- use cases --------------------------------------------------------------------------------------------

export default [
  {
    id: "UC-D01",
    title: "대상을 고르지 않고 만들려 하면 만들기가 꺼져 있고 이유가 보인다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      await t.step("문제지를 올린다", () => startWorksheet(t, SAMPLE.basic));
      await t.step("문항을 모두 확인한다", () => confirmAll(t));
      await t.step("해설지 양식 선택으로 넘어간다", async () => {
        await t.click("해설지 양식 선택");
        await t.see("해설 대상");
        await t.expect(await shownAudience(t) === "대상을 고르세요", `the audience starts unchosen (shows ${JSON.stringify(await shownAudience(t))})`);
      });
      await t.step("대상 없이는 만들기가 꺼져 있고 이유가 보인다", async () => {
        const action = await footerAction(t);
        await t.expect(action?.text === "해설 만들기", `the stage offers 해설 만들기 (got ${JSON.stringify(action)})`);
        await t.expect(action.disabled, "해설 만들기 is disabled while no audience is chosen");
        await t.see("해설 대상을 골라 주세요");
        await t.notSee("확인하지 않은 문항이 있어요");
        // Pressing the greyed button does nothing: no job starts and the stage stays.
        await t.click("해설 만들기", { roles: ".stage-footer button", force: true });
        await t.notSee("해설을 만들고 있어요…");
        await t.see("해설 대상을 골라 주세요");
        // The editing stage is not reachable yet either.
        const editStage = await t.find("해설 편집", { partial: true, roles: ".stage-nav button" });
        await t.expect(await editStage.evaluate((el) => el.getAttribute("aria-disabled") === "true"), "해설 편집 stage is marked unavailable");
      });
      await t.step("대상을 고르면 이유가 사라지고 만들기가 켜진다", async () => {
        await pickAudience(t, "중1-1");
        await t.expect(await shownAudience(t) === "중1-1", "the chosen audience is shown");
        await t.notSee("해설 대상을 골라 주세요");
        const action = await footerAction(t);
        await t.expect(action && !action.disabled, `해설 만들기 is enabled once an audience is chosen (got ${JSON.stringify(action)})`);
      });
    },
  },
  {
    id: "UC-D02",
    title: "대상과 양식(기본·수업·오답)을 고르면 선택이 표시되고 저장 뒤에도 남는다",
    screens: ["desktop-light", "phone-dark"],
    async run(t) {
      await t.step("문제지를 올려 확인한다", async () => {
        await startWorksheet(t, SAMPLE.basic);
        await confirmAll(t);
      });
      await t.step("해설지 양식으로 간다: 기본 해설이 골라져 있다", async () => {
        await t.click("해설지 양식 선택");
        await t.see("설명 구조");
        await expectFrame(t, "기본 해설");
      });
      await t.step("대상을 중2-1로 고른다", async () => {
        const groups = await (await audienceField(t)).evaluate((el) => [...el.querySelectorAll("optgroup")]
          .map((group) => `${group.label}:${[...group.children].map((option) => option.textContent.trim()).join(",")}`));
        // ADR-006 amendment 3: semesters and whole grades by school level, 고3·수능 for a 2015 or 2022 paper alike
        await t.expect(groups.length === 2 && groups[0].startsWith("중학교:") && groups[0].includes("중2 전체")
          && groups[1].startsWith("고등학교:") && groups[1].endsWith("고3·수능"), `audiences grouped by school (got ${JSON.stringify(groups)})`);
        await pickAudience(t, "중2-1");
        await t.expect(await shownAudience(t) === "중2-1", `the audience shows 중2-1 (got ${JSON.stringify(await shownAudience(t))})`);
        await t.expect(/저장하지 않은 변경/.test(await t.saveState()), `the header says the choice is unsaved (got ${JSON.stringify(await t.saveState())})`);
      });
      await t.step("오답 대비를 고른다", async () => {
        await pickFrame(t, "오답 대비");
        await t.notSee("해설지를 새로 만들까요?");
        await expectFrame(t, "오답 대비");
      });
      await t.step("수업 설명으로 바꾼다", async () => {
        await pickFrame(t, "수업 설명");
        await expectFrame(t, "수업 설명");
        await t.expect(await shownAudience(t) === "중2-1", "changing the frame keeps the audience");
      });
      await t.step("저장한다", async () => {
        await save(t);
        const saved = await savedWorksheet(t);
        await t.expect(saved?.audience === "m2s1" && saved?.frame === "lesson", `the server holds 중2-1 and 수업 설명 (got ${saved?.audience}/${saved?.frame})`);
      });
      await t.step("새로고침한 뒤 양식으로 가도 선택이 남아 있다", async () => {
        await t.page.reload({ waitUntil: "domcontentloaded" });
        await t.settle();
        await t.see("문항 확인", { timeout: 10_000 });
        await openFrameStage(t);
        await t.see("설명 구조");
        await t.expect(await shownAudience(t) === "중2-1", `after reload the audience is 중2-1 (got ${JSON.stringify(await shownAudience(t))})`);
        await expectFrame(t, "수업 설명");
        await t.expect(/저장됨/.test(await t.saveState()), "nothing is unsaved after reload");
      });
    },
  },
  {
    id: "UC-D03",
    title: "확인 안 한 문항이 있는데 양식으로 가면 확인할 문항으로 가는 길이 보인다",
    screens: ["desktop-light"],
    async run(t) {
      await t.step("문제지를 올린다", () => startWorksheet(t, SAMPLE.basic));
      await t.step("1번만 확인한다", async () => {
        await t.click("1번", { partial: true, roles: ".problem-tile" });
        await t.see("1번 문제");
        await t.click("확인하고 다음 문항으로");
        await t.see("1 / 3 확인");
      });
      await t.step("해설지 양식으로 간다", async () => {
        await t.click("해설지 양식 선택");
        await t.see("해설 대상");
        await pickAudience(t, "중1-1");
      });
      await t.step("확인 안 한 문항과 그리로 가는 버튼이 보이고 만들기는 꺼져 있다", async () => {
        await t.see("확인하지 않은 문항이 있어요");
        await t.see("2번, 3번을 확인해야 해설을 만들 수 있어요.");
        await t.expect(await t.has("문항 확인으로"), "a 문항 확인으로 button leads to the unconfirmed problems");
        const action = await footerAction(t);
        await t.expect(action?.disabled, `해설 만들기 stays disabled while problems are unconfirmed (got ${JSON.stringify(action)})`);
      });
      await t.step("문항 확인으로를 누르면 첫 미확인 문항(2번)이 열린다", async () => {
        await t.click("문항 확인으로");
        await t.see("2번 문제");
        const current = await t.page.evaluate(() => document.querySelector("nav.problem-rail [aria-current=true]")?.getAttribute("aria-label") ?? "");
        await t.expect(/^2번 문항/.test(current), `the rail marks 2번 as current (got ${JSON.stringify(current)})`);
        await t.expect(await t.has("확인하고 다음 문항으로"), "the opened problem can be confirmed right there");
      });
      await t.step("남은 문항을 확인하고 돌아가면 만들기가 켜진다", async () => {
        await t.click("확인하고 다음 문항으로");
        await t.see("3번 문제");
        await t.click("확인 완료", { roles: "button" });
        await t.see("3 / 3 확인");
        await t.click("해설지 양식 선택");
        await t.notSee("확인하지 않은 문항이 있어요");
        const action = await footerAction(t);
        await t.expect(action && !action.disabled, `해설 만들기 is enabled (got ${JSON.stringify(action)})`);
      });
    },
  },
  {
    id: "UC-D04",
    title: "해설이 있는데 대상·양식을 바꾸면 새로 만든다고 확인하고, 닫기는 그대로 둔다",
    screens: ["desktop-light"],
    async run(t) {
      await t.step("해설을 만든다", () => drafted(t, SAMPLE.single, { audience: "중1-1" }));
      await t.step("양식 단계로 간다", async () => {
        await openFrameStage(t);
        await t.see("설명 구조");
        const action = await footerAction(t);
        await t.expect(action?.text === "해설 편집으로", `with every problem drafted the stage offers 해설 편집으로 (got ${JSON.stringify(action)})`);
      });
      await t.step("대상을 중2-1로 바꾸려 하면 확인을 묻는다", async () => {
        await pickAudience(t, "중2-1");
        await t.see("해설 대상을 바꿀까요?");
        await t.see("새 대상에 맞춘 해설을 만들어요");
        await t.expect(await t.has("새로 만들기") && await t.has("닫기"), "the dialog offers 새로 만들기 and 닫기");
      });
      await t.step("닫기를 누르면 아무것도 바뀌지 않는다", async () => {
        await t.click("닫기");
        await t.notSee("해설 대상을 바꿀까요?");
        await t.expect(await shownAudience(t) === "중1-1", `the audience is still 중1-1 (got ${JSON.stringify(await shownAudience(t))})`);
        const action = await footerAction(t);
        await t.expect(action?.text === "해설 편집으로", `the drafts are kept (stage offers ${JSON.stringify(action?.text)})`);
        await t.expect(/저장됨/.test(await t.saveState()), `nothing became unsaved (got ${JSON.stringify(await t.saveState())})`);
        await t.focusIs("해설 대상");
      });
      await t.step("양식을 오답 대비로 바꾸려다 Esc로 닫는다", async () => {
        await pickFrame(t, "오답 대비");
        await t.see("해설지를 새로 만들까요?");
        await t.press("Escape");
        await t.notSee("해설지를 새로 만들까요?");
        await expectFrame(t, "기본 해설");
        const action = await footerAction(t);
        await t.expect(action?.text === "해설 편집으로", "the drafts are kept after Esc");
        await t.expect(/저장됨/.test(await t.saveState()), "nothing became unsaved after Esc");
      });
      await t.step("대상을 다시 바꾸고 새로 만들기를 고른다", async () => {
        await pickAudience(t, "중2-1");
        await t.see("해설 대상을 바꿀까요?");
        await t.click("새로 만들기");
        await t.notSee("해설 대상을 바꿀까요?");
        await t.expect(await shownAudience(t) === "중2-1", "the audience is now 중2-1");
        const action = await footerAction(t);
        await t.expect(action?.text === "해설 만들기" && !action.disabled, `the old drafts are dropped and 해설 만들기 is offered (got ${JSON.stringify(action)})`);
        await t.expect(/저장하지 않은 변경/.test(await t.saveState()), "the change waits to be saved");
      });
    },
  },
  {
    id: "UC-D05",
    title: "문항별 깊이를 바꾸면 저장되고 그 문항만 다시 만들 대상이 된다",
    screens: ["desktop-light"],
    async run(t) {
      await t.step("해설을 만든다", () => drafted(t, SAMPLE.basic, { audience: "중3-1" }));
      await t.step("문항 확인에서 2번을 연다", async () => {
        await t.click("문항 확인", { partial: true, roles: ".stage-nav button" });
        if (await t.has("2번", { partial: true, roles: ".problem-tile" })) await t.click("2번", { partial: true, roles: ".problem-tile" });
        else await t.click("2번 문항", { partial: true, roles: "nav.problem-rail button" });
        await t.see("2번 문제");
        await t.see("해설이 있는 문항이에요");
        const depth = await t.find("해설 깊이", { partial: true, roles: "select" });
        await t.expect(await depth.evaluate((el) => el.disabled), "the depth waits behind 문항 고치기 while the problem has an explanation");
      });
      await t.step("문항 고치기를 확인하고 깊이를 깊게로 바꾼다", async () => {
        await t.click("문항 고치기");
        await t.see("해설을 지우고 문항을 고칠까요?");
        await t.click("해설 지우고 고치기");
        const depth = await t.find("해설 깊이", { partial: true, roles: "select" });
        await t.expect(!(await depth.evaluate((el) => el.disabled)), "the depth is editable after 문항 고치기");
        const value = await depth.evaluate((el) => [...el.options].find((option) => option.textContent.startsWith("깊게"))?.value ?? "");
        await depth.focus();
        await depth.select(value);
        await t.settle();
        const shown = await depth.evaluate((el) => el.selectedOptions[0]?.textContent.trim() ?? "");
        await t.expect(shown.startsWith("깊게"), `the depth shows 깊게 (got ${JSON.stringify(shown)})`);
        await t.expect(/저장하지 않은 변경/.test(await t.saveState()), "the change waits to be saved");
      });
      await t.step("저장한다: 2번만 해설이 비고 깊이가 저장된다", async () => {
        await save(t);
        const saved = await savedWorksheet(t);
        const [one, two, three] = saved.problems;
        await t.expect(two.depth === "deep", `2번 depth saved as deep (got ${two.depth})`);
        await t.expect(two.solution === null, "2번 lost its explanation");
        await t.expect(one.solution !== null && three.solution !== null, "1번 and 3번 keep their explanations");
      });
      await t.step("양식에서 남은 1문항만 만들기 대상이 된다", async () => {
        await openFrameStage(t);
        const action = await footerAction(t);
        await t.expect(action?.text === "남은 1문항 해설 만들기" && !action.disabled, `the stage offers 남은 1문항 해설 만들기 (got ${JSON.stringify(action)})`);
      });
      await t.step("남은 1문항을 만든다", async () => {
        await generate(t);
        await t.see("1문항 해설을 만들었어요");
        const rail = await t.page.evaluate(() => [...document.querySelectorAll("nav.problem-rail .problem-item")].map((el) => el.getAttribute("aria-label")));
        await t.expect(rail.length === 3 && rail.every((label) => /검토할 초안|승인됨/.test(label)), `every problem has a draft again (rail ${JSON.stringify(rail)})`);
        const saved = await savedWorksheet(t);
        await t.expect(saved.problems[1].depth === "deep" && saved.problems[1].solution, "2번 has a new explanation and keeps 깊게");
      });
    },
  },
];
