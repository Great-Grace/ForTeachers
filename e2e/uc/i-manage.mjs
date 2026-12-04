// I. 해설지 관리·주소·판본 (docs/product/USE_CASES.md §3.I)
import { join } from "node:path";
import { VIEWPORTS } from "../lib/browser.mjs";
import { approveEverything, chooseFrame, confirmAll, drafted, rename, SAMPLE, save, startWorksheet } from "../lib/flows.mjs";
import { ensureDir, TestContext } from "../lib/harness.mjs";
import { worksheetId } from "../lib/screen.mjs";

const heading = (t) => t.page.evaluate(() => document.querySelector("h1")?.textContent.trim() ?? "");
const currentStage = (t) => t.page.evaluate(() => document.querySelector(".stage-nav [aria-current=step] .stage-nav-name")?.textContent.trim() ?? "");
/** The 내 해설지 list as the DOM holds it (on a phone it sits in the closed drawer): titles in order and the current one. */
const savedList = (t) => t.page.evaluate(() => {
  const items = [...document.querySelectorAll(".saved-item")];
  return { titles: items.map((item) => item.querySelector("strong")?.textContent.trim()), current: items.filter((item) => item.getAttribute("aria-current") === "page").map((item) => item.querySelector("strong")?.textContent.trim()) };
});

/** A second tab or browser driven with the same harness actions; its own screenshots go to a subfolder. */
function companion(t, page, name) {
  return new TestContext({ page, server: t.server, screen: t.screen, out: ensureDir(join(t.out, name)), touch: t.touch, log: [] });
}

async function companionErrors(t, other) {
  const errors = other.steps.flatMap((step) => step.findings.filter((f) => f.severity === "error").map((f) => `${step.title}: ${f.rule} ${f.detail}`));
  await t.expect(errors.length === 0, `the other tab broke screen rules: ${errors.join(" | ")}`);
}

const dialogOpen = (t, selector) => t.page.evaluate((selector) => Boolean(document.querySelector(`${selector}[open]`)), selector);


const versionRows = (t) => t.page.evaluate(() => [...document.querySelectorAll("dialog.version-drawer .version-row")].map((row) => ({
  name: row.querySelector("strong")?.textContent.trim(), current: row.classList.contains("current"), disabled: row.disabled,
})));

export default [
  {
    id: "UC-I01",
    title: "해설지 여러 개를 오가면 목록 순서와 현재 표시, 주소가 맞다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      let first = null;
      let second = null;
      await t.step("첫 해설지를 올리고 이름을 붙인다", async () => {
        await startWorksheet(t, SAMPLE.basic, "1단원.txt");
        await rename(t, "1단원 평가");
        first = worksheetId(t);
        await t.expect(first && (await t.url()) === `/?worksheet=${first}`, `the address names the open worksheet (${await t.url()})`);
      });
      // QA 2026-11-08: the button made an empty dated worksheet at once; it now only shows the start choices.
      await t.step("새 해설지 만들기는 시작 방법만 보여 주고 해설지를 만들지 않는다", async () => {
        await t.click("새 해설지 만들기");
        await t.see("새 문제지를 올려 주세요");
        for (const choice of ["파일 선택", "문제를 직접 입력할게요", "예제 문제지로 해 볼게요"]) await t.expect(await t.has(choice), `the start view offers ${choice}`);
        await t.expect((await t.url()) === "/", `no worksheet in the address (${await t.url()})`);
        await t.expect((await heading(t)) === "내 해설지", `the header names no worksheet (${await heading(t)})`);
        await t.focusIs("새 문제지를 올려 주세요");
        const listed = await t.api("GET", "/api/worksheets");
        await t.expect(listed.json?.worksheets?.length === 1, `nothing was created (${listed.json?.worksheets?.length} worksheets)`);
      });
      await t.step("시작 화면을 떠나도 빈 해설지는 남지 않는다", async () => {
        await t.click("1단원 평가", { partial: true, roles: ".saved-item" });
        await t.waitFor(async () => (await heading(t)) === "1단원 평가", { message: "1단원 평가 to open" });
        await t.expect((await savedList(t)).titles.length === 1, `still one worksheet: ${JSON.stringify((await savedList(t)).titles)}`);
      });
      await t.step("새 해설지를 만들어 다른 문제지를 올린다", async () => {
        await t.click("새 해설지 만들기");
        await t.see("문제지를 올려 주세요");
        await t.uploadText("2단원.txt", SAMPLE.single);
        await rename(t, "2단원 평가");
        second = worksheetId(t);
        await t.expect(second && second !== first, `the address follows the new worksheet (${await t.url()})`);
        const list = await savedList(t);
        await t.expect(JSON.stringify(list.titles) === JSON.stringify(["2단원 평가", "1단원 평가"]), `newest first: ${JSON.stringify(list.titles)}`);
        await t.expect(JSON.stringify(list.current) === JSON.stringify(["2단원 평가"]), `only the open worksheet is marked current: ${JSON.stringify(list.current)}`);
      });
      await t.step("목록에서 첫 해설지를 연다", async () => {
        await t.click("1단원 평가", { partial: true, roles: ".saved-item" });
        await t.waitFor(async () => (await heading(t)) === "1단원 평가", { message: "1단원 평가 to open" });
        await t.expect(worksheetId(t) === first, `the address names 1단원 평가 (${await t.url()})`);
        const list = await savedList(t);
        await t.expect(JSON.stringify(list.titles) === JSON.stringify(["2단원 평가", "1단원 평가"]), `opening does not reorder the list: ${JSON.stringify(list.titles)}`);
        await t.expect(JSON.stringify(list.current) === JSON.stringify(["1단원 평가"]), `the current mark moved: ${JSON.stringify(list.current)}`);
        await t.expect(await t.page.title() === "1단원 평가 - ForTeachers", `the tab title names it (${await t.page.title()})`);
        await t.see("3 확인");
      });
      await t.step("다시 두 번째 해설지로 돌아간다", async () => {
        await t.click("2단원 평가", { partial: true, roles: ".saved-item" });
        await t.waitFor(async () => (await heading(t)) === "2단원 평가", { message: "2단원 평가 to open" });
        await t.expect(worksheetId(t) === second, `the address names 2단원 평가 (${await t.url()})`);
        await t.expect(JSON.stringify((await savedList(t)).current) === JSON.stringify(["2단원 평가"]), "the current mark moved back");
        await t.see("0 / 1 확인");
      });
    },
  },
  {
    id: "UC-I02",
    title: "새로고침하거나 주소를 다시 열면 같은 해설지와 같은 단계가 열린다",
    async run(t) {
      let id = null;
      let title = "";
      await t.step("해설을 만들어 둔다", async () => {
        await drafted(t, SAMPLE.basic, { audience: "중3-1" });
        await save(t);
        id = worksheetId(t);
        title = await heading(t);
        await t.expect(id && (await currentStage(t)) === "해설 편집", `on 해설 편집 with an address (${await t.url()})`);
      });
      await t.step("새로고침한다", async () => {
        await t.expect(/저장됨/.test(await t.saveState()), "nothing is unsaved before the reload");
        await t.page.reload({ waitUntil: "domcontentloaded" });
        await t.waitFor(async () => (await heading(t)) === title, { message: "the worksheet to reopen" });
        await t.expect(worksheetId(t) === id, `same address (${await t.url()})`);
        await t.expect((await currentStage(t)) === "해설 편집", `same step (${await currentStage(t)})`);
        await t.see("검토할 초안");
      });
      await t.step("같은 주소를 새 탭에 붙여 연다", async () => {
        const page = await t.context.newPage();
        await page.setViewport(VIEWPORTS[t.viewport]);
        const other = companion(t, page, "new-tab");
        try {
          await other.goto(`/?worksheet=${id}`);
          await other.waitFor(async () => (await page.evaluate(() => document.querySelector("h1")?.textContent.trim())) === title, { message: "the linked worksheet in the new tab" });
          await t.expect(await page.evaluate(() => document.querySelector(".stage-nav [aria-current=step] .stage-nav-name")?.textContent.trim()) === "해설 편집", "the new tab opens on the same step");
        } finally {
          await page.close();
          await t.page.bringToFront();
        }
      });
      await t.step("양식 단계에서 저장한 해설지를 새로고침한다", async () => {
        await t.click("새 해설지 만들기");
        await t.uploadText("frame.txt", SAMPLE.single);
        await confirmAll(t);
        await chooseFrame(t, { audience: "중3-1" });
        await save(t);
        await t.expect((await currentStage(t)) === "해설지 양식", "on 해설지 양식 before the reload");
        const frameId = worksheetId(t);
        await t.page.reload({ waitUntil: "domcontentloaded" });
        await t.waitFor(async () => worksheetId(t) === frameId && Boolean(await currentStage(t)), { message: "the worksheet to reopen" });
        await t.expect((await currentStage(t)) === "해설지 양식", `reload keeps the step: was 해설지 양식, now ${await currentStage(t)}`);
      });
    },
  },
  {
    id: "UC-I03",
    title: "해설지를 지우면 확인을 묻고(닫기/삭제), 지운 해설지는 목록에서 사라진다",
    screens: ["desktop-light", "phone-dark"],
    async run(t) {
      let keep = "";
      let doomed = "";
      let doomedId = null;
      const askDelete = async () => {
        if (await t.has("해설지 메뉴")) {
          await t.click("해설지 메뉴");
          await t.click("이 해설지 삭제", { roles: "[role=menuitem]" });
        } else {
          await t.click("이 해설지 삭제");
        }
        await t.waitFor(() => dialogOpen(t, "dialog.alert-dialog"), { message: "the delete dialog", timeout: 3000 });
      };
      await t.step("해설지 두 개를 만든다", async () => {
        await startWorksheet(t, SAMPLE.basic, "남길.txt");
        await rename(t, "남길 해설지");
        await t.click("새 해설지 만들기");
        await t.uploadText("지울.txt", SAMPLE.single);
        await rename(t, "지울 해설지");
        keep = "남길 해설지";
        doomed = "지울 해설지";
        doomedId = worksheetId(t);
        await t.expect((await savedList(t)).titles.length === 2, "two worksheets are listed");
      });
      await t.step("삭제를 누르면 확인 대화상자가 뜬다", async () => {
        await askDelete();
        await t.see("이 해설지를 삭제할까요?");
        await t.see(`‘${doomed}’의 판본 기록과 원문 파일도 함께 지워지고 되돌릴 수 없어요.`);
        await t.expect(await t.has("닫기") && await t.has("삭제"), "the dialog offers 닫기 and 삭제");
        await t.focusIs("닫기");
      });
      await t.step("닫기를 누르면 아무것도 바뀌지 않는다", async () => {
        await t.click("닫기");
        await t.expect(!(await dialogOpen(t, "dialog.alert-dialog")), "the dialog closes");
        await t.expect((await heading(t)) === doomed && worksheetId(t) === doomedId, "the worksheet stays open");
        await t.expect((await savedList(t)).titles.length === 2, "nothing was deleted");
        await t.focusNotLost();
      });
      await t.step("Esc로도 아무것도 지우지 않고 닫힌다", async () => {
        await askDelete();
        await t.press("Escape");
        await t.expect(!(await dialogOpen(t, "dialog.alert-dialog")), "Escape closes the dialog");
        await t.expect((await savedList(t)).titles.length === 2, "nothing was deleted");
      });
      await t.step("삭제한다", async () => {
        await askDelete();
        await t.click("삭제");
        await t.waitFor(async () => !(await savedList(t)).titles.includes(doomed), { message: "the deleted worksheet to leave the list" });
        await t.expect(JSON.stringify((await savedList(t)).titles) === JSON.stringify([keep]), `only ${keep} remains: ${JSON.stringify((await savedList(t)).titles)}`);
        await t.expect(!(await t.url()).includes("worksheet="), `the address no longer names the deleted worksheet (${await t.url()})`);
        await t.see("새 문제지를 올려 주세요");
        const list = await t.api("GET", "/api/worksheets");
        await t.expect(list.status === 200 && !list.json.worksheets.some((item) => item.id === doomedId), "the server no longer lists it");
      });
    },
  },
  {
    id: "UC-I04",
    title: "판본 기록을 열어 옛 판본과 비교하고, Esc는 맨 위 창만 닫는다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      let older = null;
      await t.step("해설을 만들고 승인해 저장한다", async () => {
        await drafted(t, SAMPLE.basic, { audience: "중3-1" });
        await approveEverything(t);
        await save(t);
      });
      await t.step("판본 기록을 연다", async () => {
        await t.click("판본 기록");
        await t.waitFor(() => dialogOpen(t, "dialog.version-drawer"), { message: "the version drawer", timeout: 3000 });
        await t.waitFor(async () => (await versionRows(t)).length >= 2, { message: "the version list" });
        const rows = await versionRows(t);
        const versions = await t.api("GET", `/api/worksheets/${worksheetId(t)}/versions`);
        await t.expect(versions.json?.versions?.length === rows.length, `the drawer lists every saved version (${rows.length} rows, ${versions.json?.versions?.length} on the server)`);
        await t.expect(rows[0].current && rows[0].disabled && rows.slice(1).every((row) => !row.current && !row.disabled), `the newest row is 지금 판본 and the rest can be opened: ${JSON.stringify(rows)}`);
        await t.see("지금 판본");
        await t.focusIs("판본 기록 닫기");
        older = Number(rows[1].name.replace(/\D+/g, ""));
      });
      await t.step("이전 판본을 골라 지금과 비교한다", async () => {
        await t.click(`${older}판`, { partial: true, roles: ".version-row" });
        await t.see(`${older}판과 지금`);
        await t.see("해설 검토 상태");
        await t.see("승인됨");
        await t.focusIs("판본 목록으로");
      });
      await t.step("판본 목록으로 돌아간다", async () => {
        await t.click("판본 목록으로");
        await t.expect((await versionRows(t)).length >= 2, "the list is back");
        await t.focusIs(`${older}판`);
      });
      await t.step("되돌리기 확인 창에서 Esc는 확인 창만 닫는다", async () => {
        await t.click(`${older}판`, { partial: true, roles: ".version-row" });
        await t.click("이 판본으로 되돌리기");
        await t.waitFor(() => dialogOpen(t, "dialog.alert-dialog"), { message: "the restore confirmation", timeout: 3000 });
        await t.press("Escape");
        await t.expect(!(await dialogOpen(t, "dialog.alert-dialog")), "Escape closes the confirmation");
        await t.expect(await dialogOpen(t, "dialog.version-drawer"), "the version drawer under it stays open");
        await t.see(`${older}판과 지금`);
      });
      await t.step("Esc로 판본 기록을 닫는다", async () => {
        await t.press("Escape");
        await t.expect(!(await dialogOpen(t, "dialog.version-drawer")), "Escape closes the drawer");
        await t.focusIs("판본 기록");
      });
      await t.step("닫기 버튼으로도 닫힌다", async () => {
        await t.click("판본 기록");
        await t.waitFor(() => dialogOpen(t, "dialog.version-drawer"), { message: "the version drawer", timeout: 3000 });
        await t.click("판본 기록 닫기");
        await t.expect(!(await dialogOpen(t, "dialog.version-drawer")), "판본 기록 닫기 closes the drawer");
        await t.focusIs("판본 기록");
      });
    },
  },
  {
    id: "UC-I05",
    title: "옛 판본으로 되돌리면 확인을 묻고, 되돌린 내용이 새 판본으로 저장된다",
    async run(t) {
      let id = null;
      let oldTitle = "";
      let before = 0;
      let renamed = 0;
      await t.step("해설을 만들고 승인해 저장한다", async () => {
        await drafted(t, SAMPLE.basic, { audience: "중3-1" });
        await approveEverything(t);
        await save(t);
        id = worksheetId(t);
        oldTitle = await heading(t);
        before = (await t.api("GET", `/api/worksheets/${id}`)).json.revision;
      });
      await t.step("제목을 바꿔 새 판본을 만든다", async () => {
        await rename(t, "되돌리기 전에 바꾼 제목");
        renamed = (await t.api("GET", `/api/worksheets/${id}`)).json.revision;
        await t.expect(renamed === before + 1, `the rename saved version ${before + 1} (got ${renamed})`);
      });
      await t.step("판본 기록에서 제목을 바꾸기 전 판본을 고른다", async () => {
        await t.click("판본 기록");
        await t.waitFor(async () => (await versionRows(t)).length >= 2, { message: "the version list" });
        await t.click(`${before}판`, { partial: true, roles: ".version-row" });
        await t.see(`${before}판과 지금`);
        await t.see("해설지 제목");
        await t.see(oldTitle);
        await t.see("되돌리기 전에 바꾼 제목");
      });
      await t.step("되돌리기를 누르면 확인을 묻는다", async () => {
        await t.click("이 판본으로 되돌리기");
        await t.waitFor(() => dialogOpen(t, "dialog.alert-dialog"), { message: "the restore confirmation", timeout: 3000 });
        await t.see(`${before}판으로 되돌릴까요?`);
        await t.see("지금 내용은 판본 기록에 남아요. 고른 내용은 새 판본으로 바로 저장돼요.");
        await t.focusIs("닫기");
      });
      await t.step("닫기를 누르면 그대로다", async () => {
        await t.click("닫기");
        await t.expect(!(await dialogOpen(t, "dialog.alert-dialog")), "the confirmation closes");
        await t.expect((await heading(t)) === "되돌리기 전에 바꾼 제목", "nothing was restored");
        await t.expect((await t.api("GET", `/api/worksheets/${id}`)).json.revision === renamed, "no new version was saved");
      });
      await t.step("확인하면 되돌린 내용이 새 판본으로 저장된다", async () => {
        await t.click("이 판본으로 되돌리기");
        await t.waitFor(() => dialogOpen(t, "dialog.alert-dialog"), { message: "the restore confirmation", timeout: 3000 });
        await t.click("이 판본으로 되돌리기", { roles: "dialog.alert-dialog button" });
        await t.waitFor(async () => (await heading(t)) === oldTitle, { message: "the old title to come back" });
        await t.expect(!(await dialogOpen(t, "dialog.version-drawer")), "the drawer closes after the restore");
        await t.expect(/저장됨/.test(await t.saveState()), `the restore is saved (${await t.saveState()})`);
        const saved = (await t.api("GET", `/api/worksheets/${id}`)).json;
        await t.expect(saved.revision === renamed + 1 && saved.title === oldTitle, `a new version ${renamed + 1} holds the old title (got ${saved.revision} ${saved.title})`);
        await t.expect(saved.problems.every((problem) => problem.solution?.status === "approved"), "the restored version keeps its approvals");
        await t.expect(JSON.stringify((await savedList(t)).titles) === JSON.stringify([oldTitle]), "the list shows the restored title");
      });
      await t.step("판본 기록에 새 판본과 바꾸기 전 판본이 모두 남아 있다", async () => {
        await t.click("판본 기록");
        await t.waitFor(async () => (await versionRows(t)).length >= 3, { message: "the version list" });
        const rows = await versionRows(t);
        await t.expect(rows[0].name === `${renamed + 1}판` && rows[0].current, `the restore is the current version: ${JSON.stringify(rows[0])}`);
        await t.expect(rows.some((row) => row.name === `${renamed}판`) && rows.some((row) => row.name === `${before}판`), "the replaced version stays in the history");
        await t.click("판본 기록 닫기");
      });
    },
  },
  {
    id: "UC-I06",
    title: "두 탭에서 같은 해설지를 고치면 충돌을 알리고, 비교한 뒤 어느 쪽으로 할지 고른다",
    async run(t) {
      let id = null;
      let title = "";
      let other = null;
      let page = null;
      const editProblem = async (text) => {
        if (await t.has("1번", { partial: true, roles: ".problem-tile" })) await t.click("1번", { partial: true, roles: ".problem-tile" });
        await t.fill("문제", text, { partial: true });
        await t.expect((await t.saveState()).includes("저장하지 않은 변경"), "the edit is unsaved");
      };
      const firstText = () => t.page.evaluate(() => document.querySelector(".problem-detail textarea")?.value ?? "");
      await t.step("문제지를 올린다", async () => {
        await startWorksheet(t, SAMPLE.basic);
        id = worksheetId(t);
        title = await heading(t);
      });
      await t.step("다른 탭에서 같은 해설지를 열고 제목을 바꿔 저장한다", async () => {
        // A tab in the background gets no animation frames, so each tab is brought forward before it is used.
        page = await t.context.newPage();
        await page.setViewport(VIEWPORTS[t.viewport]);
        await page.bringToFront();
        other = companion(t, page, "other-tab");
        await other.step("같은 주소를 연다", async () => {
          await other.goto(`/?worksheet=${id}`);
          await other.waitFor(async () => (await heading(other)) === title, { message: "the worksheet in the other tab" });
        });
        await other.step("제목을 바꿔 저장한다", () => rename(other, "다른 탭에서 바꾼 제목"));
        await t.page.bringToFront();
        await companionErrors(t, other);
      });
      await t.step("이 탭에서 문항 글을 고친다", () => editProblem("방정식 3x + 3 = 12의 해를 구하시오."));
      await t.step("저장하면 충돌 안내가 뜬다", async () => {
        await t.click("저장", { roles: ".header-save" });
        await t.waitFor(() => t.page.evaluate(() => Boolean(document.querySelector("dialog.conflict-dialog[open]"))), { message: "the conflict dialog" });
        await t.see("다른 창에서 저장한 내용이 있어요");
        await t.see("자동으로 덮어쓰지 않아요");
        await t.expect(await t.has("최신 저장본과 비교"), "the dialog offers the comparison");
      }, { allowHttp: [409] });
      await t.step("최신 저장본과 비교한다", async () => {
        await t.click("최신 저장본과 비교");
        await t.see("내 편집본");
        await t.see("다른 탭에서 바꾼 제목");
        await t.see("방정식 3x + 3 = 12의 해를 구하시오.");
        await t.see("문제 글");
        await t.expect(await t.has("최신 저장본 사용") && await t.has("내 편집본으로 계속"), "both choices are offered");
      });
      await t.step("내 편집본으로 계속을 골라 저장한다", async () => {
        await t.click("내 편집본으로 계속");
        await t.expect(!(await t.page.evaluate(() => Boolean(document.querySelector("dialog.conflict-dialog[open]")))), "the dialog closes");
        await t.expect((await firstText(t)) === "방정식 3x + 3 = 12의 해를 구하시오.", "my edit is on screen");
        await t.expect((await t.saveState()).includes("저장하지 않은 변경"), "the choice is not saved by itself");
        await t.click("저장", { roles: ".header-save" });
        await t.waitFor(async () => /저장됨/.test(await t.saveState()), { message: "the save" });
        const saved = (await t.api("GET", `/api/worksheets/${id}`)).json;
        await t.expect(saved.problems[0].text === "방정식 3x + 3 = 12의 해를 구하시오." && saved.title === title, `my edit is saved over the other tab's title (${saved.title})`);
      });
      await t.step("다른 탭이 다시 제목을 바꾸고, 이 탭에서 또 고친다", async () => {
        await page.bringToFront();
        await other.step("새로고침하고 제목을 다시 바꾼다", async () => {
          await page.reload({ waitUntil: "domcontentloaded" });
          await other.waitFor(async () => (await heading(other)) === title, { message: "the other tab to reload" });
          await rename(other, "두 번째로 바꾼 제목");
        });
        await t.page.bringToFront();
        await companionErrors(t, other);
        await editProblem("방정식 4x + 3 = 11의 해를 구하시오.");
      });
      await t.step("저장해 다시 충돌이 나면 최신 저장본을 고른다", async () => {
        await t.click("저장", { roles: ".header-save" });
        await t.waitFor(() => t.page.evaluate(() => Boolean(document.querySelector("dialog.conflict-dialog[open]"))), { message: "the conflict dialog" });
        await t.click("최신 저장본과 비교");
        await t.see("두 번째로 바꾼 제목");
        await t.click("최신 저장본 사용");
        await t.waitFor(async () => (await heading(t)) === "두 번째로 바꾼 제목", { message: "the latest save on screen" });
        await t.expect((await firstText(t)) === "방정식 3x + 3 = 12의 해를 구하시오.", "the latest saved problem text is back");
        await t.expect(/저장됨/.test(await t.saveState()), `nothing is left unsaved (${await t.saveState()})`);
        await page.close();
      }, { allowHttp: [409] });
    },
  },
  {
    id: "UC-I07",
    title: "없는 주소를 열면 찾을 수 없다는 화면과 돌아갈 길이 보인다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      await t.step("없는 주소를 연다", async () => {
        await t.goto("/no-such-page");
        await t.see("페이지를 찾을 수 없어요");
        await t.see("작업공간으로 돌아가 이어서 작업해 주세요.");
        await t.expect(await t.has("작업공간으로"), "the way back is offered");
      });
      await t.step("작업공간으로를 누르면 내 작업공간이 나온다", async () => {
        await t.click("작업공간으로");
        await t.expect((await t.url()) === "/", `back at / (${await t.url()})`);
        await t.see("첫 해설지를 만들어 볼까요?");
      });
      await t.step("더 깊은 없는 주소도 같은 화면으로 답한다", async () => {
        await t.goto("/worksheets/abc/edit");
        await t.see("페이지를 찾을 수 없어요");
        await t.click("작업공간으로");
        await t.see("첫 해설지를 만들어 볼까요?");
      });
      await t.step("해설지가 하나도 없을 때 없는 해설지 주소를 연다", async () => {
        await t.goto("/?worksheet=0000000000000000000000000000dead");
        await t.see("첫 해설지를 만들어 볼까요?");
        await t.notSee("해설지를 여는 중");
        await t.expect(!(await t.url()).includes("worksheet="), `the dead link is dropped from the address (${await t.url()})`);
      });
      await t.step("해설지가 있을 때 없는 해설지 주소를 연다", async () => {
        await t.uploadText("i07.txt", SAMPLE.single);
        await t.goto("/?worksheet=0000000000000000000000000000dead");
        await t.see("새 문제지를 올려 주세요");
        await t.expect(!(await t.url()).includes("worksheet="), `the dead link is dropped from the address (${await t.url()})`);
      });
    },
  },
];
