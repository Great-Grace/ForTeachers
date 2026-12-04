// F. 해설 검토와 편집 (docs/product/USE_CASES.md §3.F)
import { drafted, SAMPLE, savedNow } from "../lib/flows.mjs";
import { headStatus, isDisabled, stepText } from "../lib/screen.mjs";

// ---- what the screen shows ------------------------------------------------------------------------------------

const stepCount = (t) => t.page.evaluate(() => document.querySelectorAll(".solution-editor .solution-block.block-step").length);
const selectedRail = (t) => t.page.evaluate(() => document.querySelector(".problem-item[aria-current=true]")?.getAttribute("aria-label") ?? "");
const fieldValue = async (t, name, options = {}) => (await t.find(name, { roles: "input, textarea", ...options })).evaluate((el) => el.value);
/** What has the keyboard focus right now: "<body>" when it fell to the page. */
const focusTarget = (t) => t.page.evaluate(() => {
  const el = document.activeElement;
  if (!el || el === document.body) return "<body>";
  return (el.getAttribute("aria-label") || el.textContent || el.tagName).replace(/\s+/g, " ").trim().slice(0, 60);
});

async function approveCurrent(t) {
  await t.click("확인하고 이 문항 승인");
  await t.see("승인했어요");
  await t.expect((await headStatus(t)) === "승인됨", `header status after approval is ${JSON.stringify(await headStatus(t))}`);
}

/** The explanation of problem `number` as the server holds it. */
async function serverSolution(t, number = "1") {
  const list = await t.api("GET", "/api/worksheets");
  const id = list.json?.worksheets?.[0]?.id;
  const got = await t.api("GET", `/api/worksheets/${id}`);
  return got.json?.problems?.find((problem) => problem.number === number)?.solution ?? null;
}

export default [
  {
    id: "UC-F01",
    title: "단계 설명을 고친다: 편집 → 완료, 승인이 풀리고 저장 전 상태가 보인다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      await t.step("해설 초안을 만든다", () => drafted(t));
      await t.step("1번을 승인하고 저장한다", async () => {
        await approveCurrent(t);
        await savedNow(t);
      });
      await t.step("풀이 2 고치기를 누른다", async () => {
        await t.click("풀이 2 고치기");
        await t.see("풀이 2 편집");
        await t.focusIs("단계 제목");
        await t.expect((await fieldValue(t, "설명", { partial: true })).includes("상수항을 이항하면"), "the body field starts with the current text");
      });
      await t.step("설명을 바꾸고 완료를 누른다", async () => {
        await t.fill("설명", "상수항 3을 우변으로 옮기면 $2x=8$이다.", { partial: true });
        await t.click("완료");
        await t.notSee("풀이 2 편집");
        const body = await stepText(t, 2);
        await t.expect(body?.includes("상수항 3을 우변으로 옮기면"), `step 2 shows the new text (got ${JSON.stringify(body)})`);
        await t.expect(!body?.includes("상수항을 이항하면"), "the old text is gone from step 2");
        await t.expect(body?.includes("수정됨"), "step 2 carries the 수정됨 badge");
        await t.focusIs("풀이 2 고치기");
      });
      await t.step("승인이 풀리고 저장 전 상태가 보인다", async () => {
        await t.notSee("승인했어요");
        await t.expect((await headStatus(t)) === "검토할 초안", `header status after the edit is ${JSON.stringify(await headStatus(t))}`);
        await t.expect((await selectedRail(t)).includes("검토할 초안"), `rail says ${JSON.stringify(await selectedRail(t))}`);
        await t.see("저장하지 않은 변경");
        await t.see("고친 내용을 먼저 저장한 뒤 승인해 주세요.");
        await t.expect(await isDisabled(t, "확인하고 이 문항 승인"), "approve waits for the save");
      });
      await t.step("저장하면 고친 글이 남고 다시 승인할 수 있다", async () => {
        await savedNow(t);
        const body = await stepText(t, 2);
        await t.expect(body?.includes("상수항 3을 우변으로 옮기면"), `step 2 keeps the edit after saving (got ${JSON.stringify(body)})`);
        const solution = await serverSolution(t);
        await t.expect(solution?.status === "draft", `server status is ${solution?.status}`);
        await t.expect(solution?.steps?.[1]?.body === "상수항 3을 우변으로 옮기면 $2x=8$이다.", `server step 2 body is ${JSON.stringify(solution?.steps?.[1]?.body)}`);
        await t.expect(!(await isDisabled(t, "확인하고 이 문항 승인")), "approve is available again after saving");
      });
    },
  },
  {
    id: "UC-F02",
    title: "고치다 취소한다: 원래 글로 돌아가고 저장하지 않은 변경이 남지 않는다",
    screens: ["desktop-light"],
    async run(t) {
      await t.step("해설 초안을 만든다", () => drafted(t));
      await t.step("1번을 승인하고 저장한다", async () => {
        await approveCurrent(t);
        await savedNow(t);
      });
      await t.step("풀이 2를 고치다가 취소를 누른다", async () => {
        await t.click("풀이 2 고치기");
        await t.fill("단계 제목", "지운 제목");
        await t.fill("설명", "버릴 설명", { partial: true });
        await t.see("저장하지 않은 변경");
        await t.click("취소");
        await t.notSee("풀이 2 편집");
        const body = await stepText(t, 2);
        await t.expect(body?.includes("상수항을 이항하면") && body.includes("양변에서"), `step 2 is back to the original (got ${JSON.stringify(body)})`);
        await t.notSee("버릴 설명");
        await t.notSee("지운 제목");
        await t.expect(!body?.includes("수정됨"), "no 수정됨 badge after cancelling");
        await t.focusIs("풀이 2 고치기");
      });
      await t.step("저장하지 않은 변경이 없고 승인이 그대로다", async () => {
        await t.notSee("저장하지 않은 변경");
        await t.expect(/저장됨/.test(await t.saveState()), `save state is ${JSON.stringify(await t.saveState())}`);
        await t.see("승인했어요");
        await t.expect((await headStatus(t)) === "승인됨", `header status is ${JSON.stringify(await headStatus(t))}`);
      });
      await t.step("Esc로도 취소된다", async () => {
        await t.click("풀이 3 고치기");
        await t.fill("설명", "Esc로 버릴 설명", { partial: true });
        await t.press("Escape");
        await t.notSee("풀이 3 편집");
        await t.notSee("Esc로 버릴 설명");
        await t.notSee("저장하지 않은 변경");
        await t.see("승인했어요");
        await t.focusIs("풀이 3 고치기");
      });
    },
  },
  {
    id: "UC-F03",
    title: "수식을 고친다: 미리보기로 렌더되고 틀린 수식은 검산 경고가 뜬다",
    screens: ["desktop-light"],
    async run(t) {
      await t.step("해설 초안을 만든다", () => drafted(t));
      await t.step("풀이 2 수식 칸에 잘못된 LaTeX를 넣는다", async () => {
        await t.click("풀이 2 고치기");
        await t.fill("수식", "\\frac{1}{", { partial: true });
        await t.see("수식 표시를 확인해 주세요");
      });
      await t.step("성립하지 않는 식으로 고치면 미리보기가 렌더된다", async () => {
        await t.fill("수식", "2 \\times 4 = 9", { partial: true });
        await t.notSee("수식 표시를 확인해 주세요");
        const rendered = await t.page.evaluate(() => Boolean(document.querySelector(".solution-block.editing .math-preview .katex")));
        await t.expect(rendered, "the formula preview renders with KaTeX");
      });
      await t.step("완료하고 저장한다", async () => {
        await t.click("완료");
        await t.notSee("풀이 2 편집");
        const body = await stepText(t, 2);
        await t.expect(body?.includes("2×4=9") || body?.includes("2 \\times 4 = 9"), `step 2 shows the new formula (got ${JSON.stringify(body)})`);
        await savedNow(t);
      });
      await t.step("검산 경고가 보이고 그대로는 승인할 수 없다", async () => {
        await t.see("맞지 않음");
        await t.see("2단계 식이 성립하지 않");
        await t.expect(await isDisabled(t, "확인하고 이 문항 승인"), "approve is blocked by the failed check");
        await t.expect(await t.has("검산 경고를 확인하고 내 판단으로 승인"), "the override is offered");
      });
    },
  },
  {
    id: "UC-F04",
    title: "정답을 틀리게 고친다: 검산 불일치 경고, 내 판단으로 승인, 기록이 남는다",
    screens: ["desktop-light"],
    async run(t) {
      await t.step("한 문항 해설 초안을 만든다", () => drafted(t, SAMPLE.single));
      await t.step("정답을 x=5로 고치고 저장한다", async () => {
        await t.click("정답 고치기");
        await t.see("정답 편집");
        await t.fill("정답", "$x = 5$", { partial: true });
        await t.click("완료");
        await savedNow(t);
      });
      await t.step("검산 불일치 경고가 보이고 그대로는 승인할 수 없다", async () => {
        await t.see("맞지 않음");
        await t.see("수정한 정답이 검증된 정답과 달라요");
        await t.expect(await isDisabled(t, "확인하고 이 문항 승인"), "approve is blocked by the failed check");
      });
      await t.step("내 판단으로 승인 대화상자를 연다", async () => {
        await t.click("검산 경고를 확인하고 내 판단으로 승인");
        await t.see("검산 경고 1건을 확인했나요?");
        await t.see("이 기록은 교사용 해설지에 남아요");
        await t.focusIs("닫기");
      });
      await t.step("내 판단으로 승인한다", async () => {
        await t.click("내 판단으로 승인");
        await t.notSee("검산 경고 1건을 확인했나요?");
        await t.see("승인했어요");
        await t.see("교사 확인함");
        await t.focusNotLost();
      });
      await t.step("저장하고 새로고침해도 승인과 확인 기록이 남는다", async () => {
        await savedNow(t);
        await t.page.reload({ waitUntil: "domcontentloaded" });
        await t.settle();
        await t.see("교사 확인함", { timeout: 10_000 });
        await t.see("승인했어요");
        const solution = await serverSolution(t);
        await t.expect(solution?.status === "approved", `server status is ${solution?.status}`);
        const failed = solution?.checks?.find((check) => check.status === "fail");
        await t.expect(failed && solution.acknowledgedChecks.includes(failed.id), "the failed check is recorded as acknowledged");
      });
      await t.step("교사용 Markdown에 확인 기록이 들어간다", async () => {
        const file = await t.download(async () => {
          await t.click("내보내기");
          await t.click("Markdown", { partial: true, roles: "[role=menuitem], button" });
        });
        const { readFileSync } = await import("node:fs");
        const text = readFileSync(file.path, "utf8");
        await t.expect(/검산 경고 1건을 교사가 확인하고 승인/.test(text), `the teacher Markdown records the override (${file.name})`);
        await t.expect(text.includes("x = 5"), "the exported answer is the teacher's");
      });
    },
  },
  {
    id: "UC-F05",
    title: "단계를 추가·삭제한다: 삭제는 확인을 거치고 초점이 이웃 단계로 간다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      await t.step("해설 초안을 만든다", () => drafted(t));
      await t.step("풀이 단계를 추가한다", async () => {
        await t.click("풀이 단계 추가");
        await t.expect((await stepCount(t)) === 4, `4 steps after adding (got ${await stepCount(t)})`);
        await t.expect((await stepText(t, 4))?.includes("추가 설명"), "the new step is the 4th");
        await t.see("저장하지 않은 변경");
        await t.expect(await isDisabled(t, "확인하고 이 문항 승인"), "an empty step cannot be approved");
      });
      await t.step("풀이 2 삭제를 누르면 확인을 묻는다", async () => {
        await t.click("풀이 2 삭제");
        await t.see("이 단계를 삭제할까요?");
        await t.focusIs("닫기");
      });
      await t.step("닫기는 아무것도 지우지 않는다", async () => {
        await t.click("닫기");
        await t.notSee("이 단계를 삭제할까요?");
        await t.expect((await stepCount(t)) === 4, "still 4 steps");
        await t.expect((await stepText(t, 2))?.includes("상수항을 이항하면"), "step 2 is still there");
        await t.focusIs("풀이 2 삭제");
      });
      await t.step("삭제하면 초점이 그 자리의 단계로 간다", async () => {
        await t.click("풀이 2 삭제");
        await t.click("이 단계 삭제");
        await t.notSee("이 단계를 삭제할까요?");
        await t.notSee("상수항을 이항하면");
        await t.expect((await stepCount(t)) === 3, `3 steps after deleting (got ${await stepCount(t)})`);
        await t.expect((await stepText(t, 2))?.includes("양변을"), `the old step 3 is now 풀이 2 (got ${JSON.stringify(await stepText(t, 2))})`);
        await t.focusIs("풀이 2 고치기");
      });
      await t.step("새 단계에 설명을 쓰고 저장한다", async () => {
        await t.click("풀이 3 고치기");
        await t.fill("설명", "구한 값을 처음 식에 넣어 본다.", { partial: true });
        await t.click("완료");
        await savedNow(t);
        const solution = await serverSolution(t);
        await t.expect(solution?.steps?.length === 3, `server keeps 3 steps (got ${solution?.steps?.length})`);
        await t.expect(!solution?.steps?.some((step) => step.body.includes("상수항을 이항하면")), "the deleted step is gone on the server");
      });
    },
  },
  {
    id: "UC-F06",
    title: "그림을 지운다: 그림 삭제 버튼이 있고 판본으로 되돌릴 수 있다",
    screens: ["desktop-light"],
    async run(t) {
      let previous = 0;
      let focusAfterDelete = "";
      await t.step("해설 초안을 만든다", () => drafted(t));
      await t.step("그래프 문항을 연다", async () => {
        await t.click("3번 문항", { partial: true, roles: ".problem-item" });
        await t.waitFor(() => t.page.evaluate(() => Boolean(document.querySelector(".solution-block.block-figure img[alt]:not([alt=''])"))), { message: "the graph figure" });
        await t.expect(await t.has("그림 삭제"), "the figure has a delete button");
      });
      await t.step("그림 삭제를 누르면 확인을 묻는다", async () => {
        await t.click("그림 삭제");
        await t.see("이 그림을 삭제할까요?");
        await t.see("해설에서 이 그림이 빠져요.");
      });
      await t.step("삭제하고 저장한다", async () => {
        await t.click("그림 삭제");
        await t.notSee("이 그림을 삭제할까요?");
        const figures = await t.page.evaluate(() => document.querySelectorAll(".solution-block.block-figure").length);
        await t.expect(figures === 0, `no figure block after deleting (got ${figures})`);
        // Checked in the last step so the restore path below still runs when this fails.
        focusAfterDelete = await focusTarget(t);
        await savedNow(t);
      });
      await t.step("판본 기록에서 직전 판본을 고른다", async () => {
        await t.click("판본 기록");
        await t.waitFor(() => t.page.evaluate(() => document.querySelectorAll(".version-row").length >= 2), { message: "two or more versions" });
        const current = await t.page.evaluate(() => Number(/(\d+)판/.exec(document.querySelector(".version-row.current")?.textContent ?? "")?.[1]));
        await t.expect(current > 1, `the current version is ${current}`);
        previous = current - 1;
        await t.click(`${previous}판`, { partial: true, roles: ".version-row" });
        await t.see(`${previous}판`);
        await t.see("그림");
      });
      await t.step("이 판본으로 되돌린다", async () => {
        await t.click("이 판본으로 되돌리기");
        await t.see(/되돌릴까요\?/);
        await t.click("이 판본으로 되돌리기");
        await t.waitFor(() => t.page.evaluate(() => !document.querySelector("dialog.version-drawer[open]")), { message: "the drawer to close" });
        await t.waitFor(() => t.page.evaluate(() => Boolean(document.querySelector(".solution-block.block-figure img[alt]:not([alt=''])"))), { message: "the figure to come back" });
        await t.expect(await t.has("그림 삭제"), "the restored figure can be deleted again");
        await t.expect((await selectedRail(t)).startsWith("3번"), `problem 3 stays selected (${await selectedRail(t)})`);
        await t.expect(/저장됨/.test(await t.saveState()), `restore saves at once (${await t.saveState()})`);
      });
      await t.step("그림을 지운 뒤 키보드 초점이 페이지로 떨어지지 않았다", async () => {
        await t.expect(focusAfterDelete !== "<body>", `focus right after confirming 그림 삭제 was on ${focusAfterDelete} (step 4 screenshot)`);
      });
    },
  },
  {
    id: "UC-F07",
    title: "승인했다 취소한다: 승인 취소 뒤 다시 승인할 수 있다",
    screens: ["desktop-light"],
    async run(t) {
      await t.step("해설 초안을 만든다", () => drafted(t));
      await t.step("1번을 승인한다", async () => {
        await approveCurrent(t);
        await t.expect((await selectedRail(t)).includes("승인됨"), `rail says ${JSON.stringify(await selectedRail(t))}`);
        await t.focusIs("다음 검토할 문항");
        await savedNow(t);
      });
      await t.step("승인 취소를 누른다", async () => {
        await t.click("승인 취소");
        await t.notSee("승인했어요");
        await t.expect((await headStatus(t)) === "검토할 초안", `header status is ${JSON.stringify(await headStatus(t))}`);
        await t.expect((await selectedRail(t)).includes("검토할 초안"), `rail says ${JSON.stringify(await selectedRail(t))}`);
        await t.focusIs("확인하고 이 문항 승인");
        await t.expect(!(await isDisabled(t, "확인하고 이 문항 승인")), "approve is available right away");
        await savedNow(t);
        const solution = await serverSolution(t);
        await t.expect(solution?.status === "draft", `server status after revoking is ${solution?.status}`);
      });
      await t.step("다시 승인한다", async () => {
        await approveCurrent(t);
        await savedNow(t);
        const solution = await serverSolution(t);
        await t.expect(solution?.status === "approved", `server status after approving again is ${solution?.status}`);
      });
    },
  },
  {
    id: "UC-F08",
    title: "다음 검토할 문항으로 간다: 초점과 선택이 다음 미승인 문항으로 옮긴다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      await t.step("해설 초안을 만든다", () => drafted(t));
      await t.step("2번을 열어 승인한다", async () => {
        await t.click("2번 문항", { partial: true, roles: ".problem-item" });
        await t.expect((await selectedRail(t)).startsWith("2번"), `2번 is selected (${await selectedRail(t)})`);
        await approveCurrent(t);
        await t.focusIs("다음 검토할 문항");
      });
      await t.step("다음 검토할 문항으로 3번에 간다", async () => {
        await t.click("다음 검토할 문항");
        await t.expect((await selectedRail(t)).startsWith("3번"), `3번 is selected (${await selectedRail(t)})`);
        await t.focusIs("3번 문제");
      });
      await t.step("3번을 승인하면 남은 1번으로 돌아간다", async () => {
        await approveCurrent(t);
        await t.focusIs("다음 검토할 문항");
        await t.click("다음 검토할 문항");
        await t.expect((await selectedRail(t)).startsWith("1번"), `wraps to 1번 (${await selectedRail(t)})`);
        await t.focusIs("1번 문제");
      });
      await t.step("마지막 문항을 승인하면 다음 버튼 대신 승인 취소에 초점이 간다", async () => {
        await approveCurrent(t);
        await t.expect(!(await t.has("다음 검토할 문항")), "no next problem once every one is approved");
        await t.focusIs("승인 취소");
      });
    },
  },
  {
    id: "UC-F09",
    title: "풀이 방법을 고른다·피한다: 반영 알림과 스타일에서 되돌리는 길",
    screens: ["desktop-light"],
    async run(t) {
      const methods = {};
      const focusAfter = {};
      await t.step("해설 초안을 만든다", () => drafted(t));
      await t.step("풀이 방법 패널을 본다", async () => {
        await t.see("풀이 방법");
        await t.see(/이 해설은 .+(으로|로) 풀었어요\./);
        Object.assign(methods, await t.page.evaluate(() => ({
          chosen: document.querySelector(".methods-chosen strong")?.textContent.trim() ?? "",
          other: document.querySelector(".methods-path .muted")?.textContent.trim() ?? "",
        })));
        await t.expect(methods.chosen && methods.other, `method names are shown (${JSON.stringify(methods)})`);
      });
      await t.step("이 방법은 피하고 싶어요를 누른다", async () => {
        await t.click("이 방법은 피하고 싶어요");
        await t.see("다음 해설부터 반영해요. 내 해설 스타일에서 되돌릴 수 있어요.");
        await t.expect(await t.page.evaluate(() => Boolean(document.querySelector(".toast"))), "a toast confirms the choice");
        await t.expect(await isDisabled(t, "다음엔 이 방법으로"), "the panel takes one answer per explanation");
        // Checked in the last step so the style journey below still runs when this fails.
        focusAfter.avoid = await focusTarget(t);
      });
      await t.step("2번에서 다른 후보를 다음엔 이 방법으로 고른다", async () => {
        await t.click("2번 문항", { partial: true, roles: ".problem-item" });
        await t.click("다음엔 이 방법으로");
        await t.see("다음 해설부터 반영해요. 내 해설 스타일에서 되돌릴 수 있어요.");
        focusAfter.prefer = await focusTarget(t);
      });
      const preference = (name) => t.page.evaluate((name) => {
        const field = [...document.querySelectorAll("fieldset.segmented")].find((el) => el.getAttribute("aria-label") === `${name} 선호`);
        return field ? field.querySelector("input:checked")?.closest("label")?.textContent.trim() ?? "" : null;
      }, name);
      await t.step("내 해설 스타일에서 반영된 것을 본다", async () => {
        await t.click("내 해설 스타일");
        await t.see("풀이 방법 선호");
        const avoided = methods.chosen.split(", ")[0];
        const preferred = methods.other.split(", ")[0];
        await t.waitFor(async () => (await preference(avoided)) === "피함", { message: `${avoided} marked 피함 (got ${await preference(avoided)})` });
        await t.expect((await preference(preferred)) === "선호", `${preferred} is 선호 (got ${await preference(preferred)})`);
        await t.see("풀이 방법 피드백");
      });
      await t.step("처음 판본으로 되돌린다", async () => {
        const button = await t.page.evaluateHandle(() => [...document.querySelectorAll(".style-version")]
          .find((item) => /^1판/.test(item.querySelector("strong")?.textContent ?? ""))?.querySelector("button") ?? null);
        const element = button.asElement();
        await t.expect(element, "the first style version offers 이 판본으로 되돌리기");
        await element.click();
        await t.settle();
        await t.see("1판으로 되돌릴까요?");
        await t.click("이 판본으로 되돌리기");
        await t.see("1판으로 되돌렸어요");
        const avoided = methods.chosen.split(", ")[0];
        const preferred = methods.other.split(", ")[0];
        for (const name of [avoided, preferred]) {
          const value = await preference(name);
          await t.expect(value === null || value === "없음", `${name} is back to 없음 (got ${value})`);
        }
      });
      await t.step("방법을 고른 뒤 키보드 초점이 페이지로 떨어지지 않았다", async () => {
        await t.expect(focusAfter.avoid !== "<body>" && focusAfter.prefer !== "<body>",
          `focus after 이 방법은 피하고 싶어요: ${focusAfter.avoid}; after 다음엔 이 방법으로: ${focusAfter.prefer} (steps 3-4 screenshots)`);
      });
    },
  },
];
