// J. 내 해설 스타일 (docs/product/USE_CASES.md §3.J, ADR-012)
import { Failure } from "../lib/harness.mjs";
import { drafted, save, SAMPLE } from "../lib/flows.mjs";
import { focusKept, soft } from "../lib/screen.mjs";

const SAVED = "저장했어요. 다음에 만드는 해설부터 적용되고, 이미 만든 해설은 그대로예요.";
const NO_PROPOSAL = "해설을 고친 흐름에서 스타일을 바꾸자는 제안이 생기면 여기에 보여 드려요.";
/** The prose blocks of one offline explanation, by the name their 고치기 button carries. */
const PROSE_BLOCKS = ["핵심 개념", "풀이 1", "풀이 2", "풀이 3", "확인", "교사용 메모"];

/** What the style page shows right now, read from the screen. */
const shown = (t) => t.page.evaluate(() => {
  const text = (el) => (el?.textContent ?? "").replace(/\s+/g, " ").trim();
  const checked = (fieldset) => text([...(fieldset?.querySelectorAll("input[type=radio]") ?? [])].find((input) => input.checked)?.labels?.[0]);
  return {
    granularity: checked(document.querySelector("fieldset[aria-label='설명 세밀도']")),
    chips: [...document.querySelectorAll("ul[aria-label='강조할 점 목록'] > li > span")].map(text),
    methods: [...document.querySelectorAll("ul[aria-label='풀이 방법'] > li")].map((li) => ({
      name: text(li.querySelector(".style-method-name strong")), hint: text(li.querySelector(".style-method-name .muted")),
      choice: checked(li.querySelector("fieldset")),
    })),
    proposals: [...document.querySelectorAll(".style-proposal")].map((li) => ({ title: text(li.querySelector("strong")), detail: text(li.querySelector("p")) })),
    versions: [...document.querySelectorAll(".style-version")].map((li) => ({
      label: `${text(li.querySelector(".style-version-head strong"))} ${text(li.querySelector(".style-version-head strong + span"))}`,
      current: li.classList.contains("current") && Boolean(li.querySelector(".style-version-now")),
      rollback: [...li.querySelectorAll("button")].some((button) => text(button) === "이 판본으로 되돌리기"),
    })),
  };
});

async function openStyle(t) {
  await t.click("내 해설 스타일");
  await t.see("판본 기록", { timeout: 10_000 });
  await t.expect((await t.url()) === "/style", `the style page lives at /style (got ${await t.url()})`);
}

/** Picks 없음/선호/피함 in one method's row, the way a teacher taps the segment. */
async function chooseMethod(t, name, choice) {
  await t.click(choice, { roles: `fieldset[aria-label="${name} 선호"] input[type=radio]` });
  const row = (await shown(t)).methods.find((method) => method.name === name);
  await t.expect(row?.choice === choice, `${name} shows ${choice} after choosing it (row: ${JSON.stringify(row)})`);
}

async function searchMethods(t, query) {
  await t.fill("방법 찾기", query, { roles: "input[type=search]" });
  await t.settle(150);
}

/** Rewrites one prose block of the open explanation through its 고치기 form. */
async function rewriteBlock(t, heading, body) {
  await t.click(`${heading} 고치기`);
  await t.fill("설명", body, { partial: true, roles: "section.solution-block.editing textarea.grow-field" });
  await t.click("완료");
}

async function rewriteAll(t, body) {
  for (const heading of PROSE_BLOCKS) await rewriteBlock(t, heading, body);
  const edited = await t.page.evaluate(() => [...document.querySelectorAll("section.solution-block")]
    .filter((el) => el.querySelector(".block-head")?.textContent.includes("수정됨")).length);
  await t.expect(edited >= PROSE_BLOCKS.length, `${PROSE_BLOCKS.length} blocks carry 수정됨 after editing (got ${edited})`);
  await save(t);
}

/** The teacher's edits can raise a sentence rule (ADR-016 A) next to the 세밀도 proposal (ADR-012), so a step names
    the proposal it means by its title: that one alone, and the titles of the rest in the order shown. */
function pickProposal(proposals, title) {
  return { mine: proposals.filter((item) => item.title === title), rest: proposals.filter((item) => item.title !== title).map((item) => item.title) };
}

/** Presses 반영 or 넘기기 on the card with this title, not on the first card that has such a button. */
async function pressOnProposal(t, title, button) {
  const at = (await shown(t)).proposals.findIndex((item) => item.title === title);
  if (at < 0) throw new Failure(`no proposal titled "${title}" to press ${button} on`);
  await t.click(button, { roles: `.style-proposals > li:nth-child(${at + 1}) button` });
}

/** After 반영 or 넘기기: that proposal is gone, every other one is still listed, and the empty line shows only when
    nothing is left. */
async function proposalGone(t, title, rest) {
  const { mine, rest: left } = pickProposal((await shown(t)).proposals, title);
  await t.expect(mine.length === 0, `"${title}" leaves the list (still shown ${mine.length} time(s))`);
  await t.expect(JSON.stringify(left) === JSON.stringify(rest), `the other proposals stay as they were (before ${JSON.stringify(rest)}, now ${JSON.stringify(left)})`);
  if (rest.length) await t.notSee(NO_PROPOSAL);
  else await t.see(NO_PROPOSAL);
}

async function apiStyle(t) {
  const style = await t.api("GET", "/api/style");
  if (style.status !== 200) throw new Failure(`GET /api/style answered ${style.status}`);
  return style.json;
}

export default [
  {
    id: "UC-J01",
    title: "설명 세밀도와 강조할 점을 저장하면 새 판본이 생기고 다음 해설부터 적용된다고 알려 준다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      await t.step("내 해설 스타일을 연다", async () => {
        await t.openApp();
        await openStyle(t);
        const now = await shown(t);
        await t.expect(now.granularity === "보통", `a new teacher starts at 보통 (got ${now.granularity})`);
        await t.expect(now.versions.length === 1 && now.versions[0].current && now.versions[0].label === "1판 처음", `one version, 1판 처음, current (got ${JSON.stringify(now.versions)})`);
        await t.see("아직 없어요.");
      });
      await t.step("설명 세밀도를 자세히로 바꾼다", async () => {
        await t.click("자세히", { roles: "fieldset[aria-label='설명 세밀도'] input[type=radio]" });
        await t.expect((await shown(t)).granularity === "자세히", "자세히 is the chosen granularity");
      });
      await t.step("강조할 점을 Enter와 추가 버튼으로 하나씩 더한다", async () => {
        await t.fill("새 항목", "단위 확인");
        await t.press("Enter");
        await t.focusIs("새 항목");
        await t.expect((await t.page.$eval("#style-emphasis-input", (el) => el.value)) === "", "the field empties after Enter adds the item");
        await t.fill("새 항목", "조건 다시 읽기");
        await t.click("추가");
        const now = await shown(t);
        await t.expect(JSON.stringify(now.chips) === JSON.stringify(["단위 확인", "조건 다시 읽기"]), `both items are listed in order (got ${JSON.stringify(now.chips)})`);
        await t.see("2 / 8개");
      });
      await t.step("같은 항목을 또 넣으면 이미 있다고 알려 준다", async () => {
        await t.fill("새 항목", "단위 확인");
        await t.press("Enter");
        await t.see("이미 있는 항목이에요.");
        await t.expect((await shown(t)).chips.length === 2, "the duplicate is not added");
        await t.fill("새 항목", "");
        await t.notSee("이미 있는 항목이에요.");
      });
      await t.step("스타일을 저장한다", async () => {
        await t.click("스타일 저장");
        await t.see(SAVED);
        await focusKept(t);
        const now = await shown(t);
        await t.expect(now.versions[0]?.label === "2판 설정 저장" && now.versions[0].current, `2판 설정 저장 is the current version (got ${JSON.stringify(now.versions)})`);
        await t.expect(now.versions.length === 2 && !now.versions[1].current && now.versions[1].rollback, "1판 stays listed with 이 판본으로 되돌리기");
        const style = await apiStyle(t);
        await t.expect(style.policy.version === 2 && style.policy.granularity === "fine"
          && JSON.stringify(style.policy.emphasis) === JSON.stringify(["단위 확인", "조건 다시 읽기"]),
        `the server holds version 2, fine, both items (got ${JSON.stringify(style.policy)})`);
      });
      await t.step("새로 고쳐도 저장한 스타일이 그대로다", async () => {
        await t.page.reload({ waitUntil: "domcontentloaded" });
        await t.see("판본 기록", { timeout: 10_000 });
        const now = await shown(t);
        await t.expect(now.granularity === "자세히", `자세히 survives a reload (got ${now.granularity})`);
        await t.expect(JSON.stringify(now.chips) === JSON.stringify(["단위 확인", "조건 다시 읽기"]), `items survive a reload (got ${JSON.stringify(now.chips)})`);
        await t.expect(now.versions[0]?.label === "2판 설정 저장" && now.versions[0].current, "2판 is still current");
      });
    },
  },
  {
    id: "UC-J02",
    title: "풀이 방법을 찾아 선호·피함으로 두고, 없는 말로 찾으면 안내를 본다",
    async run(t) {
      await t.step("내 해설 스타일을 연다", async () => {
        await t.openApp();
        await openStyle(t);
        await t.see("아직 고른 방법이 없어요. 찾거나 모든 방법을 펼쳐 골라 주세요.");
        await t.expect((await shown(t)).methods.length === 0, "no method rows before searching");
      });
      await t.step("근의 공식을 찾아 선호로 둔다", async () => {
        await searchMethods(t, "근의 공식");
        const rows = (await shown(t)).methods;
        await t.expect(rows.some((row) => row.name === "근의 공식"), `근의 공식 is found (rows: ${JSON.stringify(rows.map((row) => row.name))})`);
        await t.expect(rows.every((row) => `${row.name} ${row.hint}`.includes("근의 공식")), `every row matches the search (rows: ${JSON.stringify(rows)})`);
        await chooseMethod(t, "근의 공식", "선호");
      });
      await t.step("자리표시자의 예(판별식)로 찾아 피함으로 둔다", async () => {
        await searchMethods(t, "판별식");
        const rows = (await shown(t)).methods;
        await t.expect(rows.some((row) => row.name === "판별식"), `판별식 is found (rows: ${JSON.stringify(rows.map((row) => row.name))})`);
        await t.expect(!rows.some((row) => row.name === "근의 공식"), "a chosen method that does not match stays out of the results");
        await chooseMethod(t, "판별식", "피함");
      });
      await t.step("없는 말로 찾으면 다른 말로 찾으라고 알려 준다", async () => {
        await searchMethods(t, "없는풀이방법xyz");
        await t.see("맞는 방법이 없어요. 다른 말로 찾아 주세요.");
        await t.expect((await shown(t)).methods.length === 0, "no rows for a word that matches nothing");
      });
      await t.step("검색을 지우면 고른 방법이 먼저 보인다", async () => {
        await searchMethods(t, "");
        await t.notSee("맞는 방법이 없어요.");
        const rows = (await shown(t)).methods;
        await t.expect(JSON.stringify(rows.map((row) => [row.name, row.choice])) === JSON.stringify([["근의 공식", "선호"], ["판별식", "피함"]]),
          `only the chosen methods, with their choices (got ${JSON.stringify(rows)})`);
        await t.find("모든 방법 보기", { partial: true });
      });
      await t.step("스타일을 저장한다", async () => {
        await t.click("스타일 저장");
        await t.see(SAVED);
        const style = await apiStyle(t);
        const id = (name) => style.methodCatalog.find((method) => method.name === name)?.id;
        await t.expect(style.policy.version === 2 && style.policy.methods[id("근의 공식")] === "prefer" && style.policy.methods[id("판별식")] === "avoid"
          && Object.keys(style.policy.methods).length === 2, `the server holds the two choices (got ${JSON.stringify(style.policy.methods)})`);
      });
      await t.step("새로 고쳐도 고른 방법이 남는다", async () => {
        await t.page.reload({ waitUntil: "domcontentloaded" });
        await t.see("판본 기록", { timeout: 10_000 });
        const rows = (await shown(t)).methods;
        await t.expect(JSON.stringify(rows.map((row) => [row.name, row.choice])) === JSON.stringify([["근의 공식", "선호"], ["판별식", "피함"]]),
          `the choices survive a reload (got ${JSON.stringify(rows)})`);
      });
      await t.step("모든 방법을 펼쳤다가 고른 방법만 보기로 접는다", async () => {
        const all = (await apiStyle(t)).methodCatalog.length;
        await t.click("모든 방법 보기", { partial: true });
        await t.expect((await shown(t)).methods.length === all, `every catalog method is listed when expanded (${all})`);
        await t.click("고른 방법만 보기");
        await t.expect((await shown(t)).methods.length === 2, "collapsing leaves the two chosen methods");
      });
      await t.step("피타고라스로 찾으면 서로 구별되는 방법이 나온다", async () => {
        await searchMethods(t, "피타고라스");
        const names = (await shown(t)).methods.map((row) => row.name);
        await t.expect(names.length > 0, "피타고라스 finds a method");
        const twice = names.filter((name, at) => names.indexOf(name) !== at);
        await t.expect(twice.length === 0, `each result can be told apart, but ${JSON.stringify([...new Set(twice)])} is listed more than once (results: ${JSON.stringify(names)})`);
      });
    },
  },
  {
    id: "UC-J03",
    title: "옛 스타일 판본으로 되돌리면 확인을 거쳐 새 판본으로 기록된다",
    async run(t) {
      await t.step("내 해설 스타일을 연다", async () => {
        await t.openApp();
        await openStyle(t);
      });
      await t.step("자세히와 강조할 점을 저장해 2판을 만든다", async () => {
        await t.click("자세히", { roles: "fieldset[aria-label='설명 세밀도'] input[type=radio]" });
        await t.fill("새 항목", "단위 확인");
        await t.press("Enter");
        await t.click("스타일 저장");
        await t.see(SAVED);
        const now = await shown(t);
        await t.expect(now.versions[0]?.label === "2판 설정 저장" && now.versions[0].current, `2판 is current (got ${JSON.stringify(now.versions)})`);
      });
      await t.step("1판으로 되돌리기를 누르면 무엇이 바뀌는지 묻는다", async () => {
        await t.click("이 판본으로 되돌리기");
        await t.see("1판으로 되돌릴까요?");
        await t.see("새 판본으로 기록");
        await t.expect(await t.has("이 판본으로 되돌리기", { roles: "dialog[open] button" }), "the dialog offers 이 판본으로 되돌리기");
      });
      await t.step("닫기를 누르면 아무것도 바뀌지 않는다", async () => {
        await t.click("닫기", { roles: "dialog[open] button" });
        await t.notSee("1판으로 되돌릴까요?");
        await t.focusIs("이 판본으로 되돌리기");
        const now = await shown(t);
        await t.expect(now.granularity === "자세히" && now.chips.join() === "단위 확인", `the draft is untouched (got ${JSON.stringify(now)})`);
        await t.expect(now.versions.length === 2 && now.versions[0].label === "2판 설정 저장" && now.versions[0].current, "still two versions, 2판 current");
        await t.expect((await apiStyle(t)).policy.version === 2, "the server is still on version 2");
      });
      await t.step("확인하고 1판으로 되돌린다", async () => {
        await t.click("이 판본으로 되돌리기");
        await t.click("이 판본으로 되돌리기", { roles: "dialog[open] button" });
        await t.see("1판으로 되돌렸어요. 다음 해설부터 적용돼요.");
        await focusKept(t);
        const now = await shown(t);
        await t.expect(now.granularity === "보통" && now.chips.length === 0, `the page shows 1판's settings (got ${JSON.stringify({ granularity: now.granularity, chips: now.chips })})`);
        await t.expect(JSON.stringify(now.versions.map((v) => v.label)) === JSON.stringify(["3판 되돌리기", "2판 설정 저장", "1판 처음"]),
          `the rollback is a new version on top (got ${JSON.stringify(now.versions)})`);
        await t.expect(now.versions[0].current && !now.versions[0].rollback && now.versions[1].rollback && now.versions[2].rollback, "3판 is current; 1판 and 2판 can still be restored");
        const style = await apiStyle(t);
        await t.expect(style.policy.version === 3 && style.policy.granularity === "normal" && style.policy.emphasis.length === 0,
          `the server holds version 3 with 1판's settings (got ${JSON.stringify(style.policy)})`);
      });
    },
  },
  {
    id: "UC-J04",
    title: "편집 습관에서 나온 세밀도 제안을 반영하거나 넘기면 알림이 뜨고 목록에서 사라진다",
    async run(t) {
      const SHORTER = "설명을 더 간단히 해 볼까요?";
      const LONGER = "설명을 더 자세히 해 볼까요?";
      let rest = [];
      await t.step("해설을 만든다", () => drafted(t, SAMPLE.single));
      await t.step("여섯 블록을 짧게 고치고 저장한다", () => rewriteAll(t, "줄였다."));
      await t.step("내 해설 스타일에 더 간단히 하자는 제안이 보인다", async () => {
        await openStyle(t);
        const { proposals } = await shown(t);
        const { mine, rest: others } = pickProposal(proposals, SHORTER);
        rest = others;
        await t.expect(mine.length === 1, `one 더 간단히 proposal (got ${JSON.stringify(proposals)})`);
        await t.expect(/최근 수정 6건/.test(mine[0].detail) && mine[0].detail.includes("'간단히'로 바꾸면 다음 해설부터 적용돼요"),
          `the proposal says why and what it changes (got ${JSON.stringify(mine[0].detail)})`);
      });
      await t.step("제안을 반영한다", async () => {
        await pressOnProposal(t, SHORTER, "반영");
        await t.see("제안을 반영했어요. 다음 해설부터 적용돼요.");
        await focusKept(t);
        await proposalGone(t, SHORTER, rest);
        const now = await shown(t);
        await t.expect(now.granularity === "간단히", `세밀도 is 간단히 now (got ${now.granularity})`);
        await t.expect(now.versions[0]?.label === "2판 제안 반영" && now.versions[0].current, `2판 제안 반영 is current (got ${JSON.stringify(now.versions)})`);
        await t.expect((await apiStyle(t)).policy.granularity === "coarse", "the server holds coarse");
      });
      await t.step("해설지로 돌아가 여섯 블록을 길게 고치고 저장한다", async () => {
        await t.click("해설지", { partial: true, roles: ".saved-item" });
        if (!(await t.has("핵심 개념 고치기"))) await t.click("해설 편집", { partial: true, roles: ".stage-nav button" });
        await rewriteAll(t, "이 단계에서 왜 이 식을 세우는지 학생이 스스로 말할 수 있도록 조건을 하나씩 다시 짚어 준다.");
      });
      await t.step("내 해설 스타일에 더 자세히 하자는 제안이 보인다", async () => {
        await openStyle(t);
        const { proposals } = await shown(t);
        const { mine, rest: others } = pickProposal(proposals, LONGER);
        rest = others;
        await t.expect(mine.length === 1, `one 더 자세히 proposal (got ${JSON.stringify(proposals)})`);
        await t.expect(mine[0].detail.includes("'보통'으로 바꾸면"), `it proposes one step up, to 보통 (got ${JSON.stringify(mine[0].detail)})`);
      });
      await t.step("제안을 넘긴다", async () => {
        await pressOnProposal(t, LONGER, "넘기기");
        await t.see("제안을 넘겼어요.");
        await focusKept(t);
        await proposalGone(t, LONGER, rest);
        const now = await shown(t);
        await t.expect(now.granularity === "간단히" && now.versions[0]?.label === "2판 제안 반영" && now.versions[0].current && now.versions.length === 2,
          `넘기기 changes nothing else (got ${JSON.stringify({ granularity: now.granularity, versions: now.versions })})`);
      });
      await t.step("새로 고쳐도 넘긴 제안은 돌아오지 않는다", async () => {
        await t.page.reload({ waitUntil: "domcontentloaded" });
        await t.see("판본 기록", { timeout: 10_000 });
        await proposalGone(t, LONGER, rest);
      });
    },
  },
  {
    id: "UC-J05",
    title: "스타일을 고치다 저장하지 않고 나가려 하면 고친 것이 사라진다고 알려 준다",
    async run(t) {
      const prompts = [];
      t.page.on("dialog", async (dialog) => { prompts.push(dialog.type()); await dialog.dismiss().catch(() => {}); });
      const editDraft = async () => {
        await t.click("자세히", { roles: "fieldset[aria-label='설명 세밀도'] input[type=radio]" });
        await t.fill("새 항목", "단위 확인");
        await t.press("Enter");
        const now = await shown(t);
        await t.expect(now.granularity === "자세히" && now.chips.join() === "단위 확인", "the draft holds the changes");
      };
      await t.step("내 해설 스타일을 연다", async () => {
        await t.openApp();
        await openStyle(t);
      });
      await t.step("세밀도와 강조할 점을 고치고 저장하지 않는다", editDraft);
      await t.step("새로 고치려 하면 브라우저가 떠나기 전에 묻는다", async () => {
        await t.page.reload({ waitUntil: "domcontentloaded", timeout: 3000 }).catch(() => {});
        await t.see("판본 기록", { timeout: 10_000 });
        // Soft: a missing prompt is recorded on this step, and the in-app leave below still gets checked.
        soft(t, prompts.includes("beforeunload"), `reloading with unsaved style changes did not ask first; the changes are gone (dialogs seen: ${JSON.stringify(prompts)})`);
      });
      await t.step("고친 것이 남아 있지 않으면 다시 고친다", async () => {
        const now = await shown(t);
        if (!(now.granularity === "자세히" && now.chips.join() === "단위 확인")) await editDraft();
      });
      await t.step("저장하지 않은 채 새 해설지 만들기를 누르면 사라진다고 알려 준다", async () => {
        await t.click("새 해설지 만들기");
        const warned = await t.see(/저장하지 않은|사라/, { timeout: 3000 }).then(() => true, () => false);
        await t.expect(warned, `unsaved style changes were dropped without a word: the click went to ${await t.url()} and nothing said the changes would be lost`);
        await t.expect((await t.url()) === "/style", `the warning keeps the teacher on /style until they choose (got ${await t.url()})`);
      });
      await t.step("남기로 하면 고친 것이 그대로다", async () => {
        if (await t.has("닫기", { roles: "dialog[open] button" })) await t.click("닫기", { roles: "dialog[open] button" });
        const now = await shown(t);
        await t.expect(now.granularity === "자세히" && now.chips.join() === "단위 확인", `the draft survives staying (got ${JSON.stringify(now)})`);
      });
    },
  },
];
