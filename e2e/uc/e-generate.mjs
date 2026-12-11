// E. 해설 만들기와 처음부터 끝까지 (docs/product/USE_CASES.md §3.E)
import { approveAll, chooseFrame, confirmAll, drafted, generate, SAMPLE, save, startWorksheet } from "../lib/flows.mjs";
import { savedWorksheet } from "../lib/screen.mjs";
import { scanPng } from "./b-upload.mjs";

// ---- helpers for E02-E08 ----------------------------------------------------------------------------------

/** A worksheet of `count` distinct one-step problems; the offline generator makes 4 at a time, ~0.8 s each, so 20
    problems keep a job running for about four seconds — long enough to watch it. */
const many = (count) => {
  const tag = Date.now() % 9000 + 1000;
  return `${Array.from({ length: count }, (_, i) => `${i + 1}. 일차방정식 x + ${tag + i} = ${tag + 2 * i + 7}의 해를 구하시오.`).join("\n\n")}\n`;
};

/** The running job card's count, "N / M문항". */
async function progress(t) {
  const match = /(\d+) \/ (\d+)문항/.exec(await t.text());
  return match ? { done: Number(match[1]), total: Number(match[2]) } : null;
}

const running = async (t) => (await t.text()).includes("해설을 만들고 있어요…") && Boolean(await progress(t));

/** The document stage's problem rail as the screen reader hears it ("3번 문항, 검토할 초안"). */
const rail = (t) => t.page.evaluate(() => [...document.querySelectorAll("nav.problem-rail .problem-item")].map((el) => el.getAttribute("aria-label") ?? ""));

const openProblem = (t, number) => t.click(`${number}번 문항`, { partial: true, roles: "nav.problem-rail button" });

/** The problem open in the editor ("2번 문제"). */
const openedProblem = (t) => t.page.evaluate(() => document.querySelector(".editor-problem")?.getAttribute("aria-label") ?? "");

async function approveButton(t) {
  return t.page.evaluate(() => {
    const button = document.querySelector(".review-panel button.review-approve");
    return button ? { disabled: button.disabled } : null;
  });
}

/** Whether an element's box is at least partly inside the viewport (what the teacher actually sees). */
const onScreen = (t, selector) => t.page.evaluate((sel) => {
  const el = document.querySelector(sel);
  if (!el) return false;
  const rect = el.getBoundingClientRect();
  return rect.bottom > 0 && rect.top < window.innerHeight && rect.height > 0;
}, selector);

const startGeneration = (t) => t.click("해설 만들기", { partial: true, roles: ".stage-footer button" });

/** The offline generator takes ten seconds over '느린' and cannot read '글자가 깨진' (scripts/offline_server.py). */
const SLOW_AND_UNREAD = "1. 느린 문항: 방정식 2x + 3 = 11의 해를 구하시오.\n\n2. 글자가 깨진 문항: x + 1 = 2를 푸시오.\n";

/** The offline generator drops the first answer of a '잠깐 끊긴' problem and drafts it the second time. */
const DROPPED_ONCE = "1. 방정식 2x + 3 = 11의 해를 구하시오.\n\n2. 응답이 잠깐 끊긴 문항: x + 1 = 2를 푸시오.\n";

export default [
  {
    id: "UC-E01",
    title: "처음부터 끝까지: 올리기 → 확인 → 양식 → 만들기 → 승인 → 저장 → 미리보기",
    screens: ["desktop-light", "phone-light", "desktop-dark"],
    async run(t) {
      await t.step("문제지를 올린다", () => startWorksheet(t, SAMPLE.basic));
      await t.step("문항을 모두 확인한다", () => confirmAll(t));
      await t.step("대상과 양식을 고른다", () => chooseFrame(t, { audience: "중3-1" }));
      await t.step("해설을 만든다", () => generate(t));
      await t.step("문항마다 승인한다", () => approveAll(t));
      await t.step("저장한다", () => save(t));
      await t.step("미리보기를 연다", async () => {
        await t.click("미리보기", { roles: "button, [role=tab], [role=radio], input[type=radio]" });
        await t.see(/미리보기|PDF/);
      });
    },
  },
  {
    id: "UC-E02",
    title: "만드는 동안 진행(N/M문항)을 보고, 먼저 끝난 문항부터 검토한다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      await t.step("20문항을 올려 확인하고 대상을 고른다", async () => {
        await startWorksheet(t, many(20));
        await confirmAll(t);
        await chooseFrame(t, { audience: "중1-1" });
      });
      await t.step("해설 만들기를 누르면 진행 카드가 N / 20문항으로 보인다", async () => {
        await startGeneration(t);
        await t.see("해설을 만들고 있어요…");
        const now = await progress(t);
        await t.expect(now && now.total === 20 && now.done < 20, `the card counts N / 20문항 while running (got ${JSON.stringify(now)})`);
        const bar = await t.find("해설을 만들고 있어요…", { roles: "[role=progressbar]" });
        const values = await bar.evaluate((el) => ({ max: el.getAttribute("aria-valuemax"), now: el.getAttribute("aria-valuenow") }));
        await t.expect(values.max === "20", `the progress bar's maximum is 20 (got ${values.max})`);
        await t.expect(/^\d+$/.test(values.now ?? ""), `the progress bar has a current value (got ${values.now})`);
      });
      await t.step("아직 만드는 문항을 열면 기다리는 중이라고 보인다", async () => {
        await t.expect(await running(t), "the job is still running (test timing: 20 problems should take ~4 s)");
        await openProblem(t, 20);
        await t.expect(await openedProblem(t) === "20번 문제", `20번 is open (got ${JSON.stringify(await openedProblem(t))})`);
        await t.see("완성되면 이 자리에 바로 나타나요");
      });
      await t.step("먼저 끝난 문항을 열어 검토하고 승인한다", async () => {
        await t.waitFor(async () => (await rail(t)).some((label) => label.includes("검토할 초안")), { message: "a first draft to arrive" });
        await t.expect(await running(t), "the job is still running while the first draft is reviewed");
        const first = (await rail(t)).find((label) => label.includes("검토할 초안"));
        const number = /^(\d+)번/.exec(first)[1];
        await openProblem(t, number);
        await t.expect(await openedProblem(t) === `${number}번 문제`, `${number}번 is open`);
        const approve = await approveButton(t);
        await t.expect(approve && !approve.disabled, `the arrived draft can be approved while the rest are made (got ${JSON.stringify(approve)})`);
        await t.click("확인하고 이 문항 승인");
        await t.see("승인했어요");
        t.approvedNumber = number;
      });
      await t.step("다 만들면 결과 카드가 보이고 먼저 한 승인은 남아 있다", async () => {
        await t.waitFor(async () => (await t.text()).includes("20문항 해설을 만들었어요"), { timeout: 30_000, message: "the job to finish" });
        const labels = await rail(t);
        await t.expect(labels.length === 20, `20 problems in the rail (got ${labels.length})`);
        const approved = labels.filter((label) => label.includes("승인됨"));
        await t.expect(approved.length === 1 && approved[0].startsWith(`${t.approvedNumber}번`), `${t.approvedNumber}번 stays approved after the job ends (rail ${JSON.stringify(approved)})`);
        await t.expect(labels.every((label) => /검토할 초안|승인됨/.test(label)), `every problem has a draft (rail ${JSON.stringify(labels.filter((label) => !/검토할 초안|승인됨/.test(label)))})`);
      });
      await t.step("20문항 목록의 줄은 겹치지 않고, 창 자체는 스크롤되지 않는다", async () => {
        // Rows in the rail's max-height column once shrank into each other (36px rows, badges over the next row),
        // and an unpositioned scroller let the window itself scroll (DESIGN.md v3.2, problem rail).
        const layout = await t.page.evaluate(() => {
          const target = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--target"));
          const rows = [...document.querySelectorAll("nav.problem-rail .problem-item")];
          const heights = rows.map((el) => el.getBoundingClientRect().height);
          const squeezed = rows.filter((el) => el.scrollHeight > el.clientHeight + 1).map((el) => `${el.getAttribute("aria-label")} ${el.clientHeight}/${el.scrollHeight}px`);
          return { target, rows: rows.length, shortest: Math.min(...heights), squeezed, page: document.scrollingElement.scrollHeight, window: window.innerHeight };
        });
        await t.expect(layout.rows === 20 && layout.shortest >= layout.target - 0.5, `every rail row keeps at least the ${layout.target}px target (shortest ${layout.shortest}px of ${layout.rows})`);
        await t.expect(layout.squeezed.length === 0, `no rail row is shorter than its content (${layout.squeezed.slice(0, 3).join("; ")})`);
        await t.expect(layout.page <= layout.window + 1, `the window does not scroll (document ${layout.page}px in a ${layout.window}px window)`);
      });
      await t.step("저장하면 승인과 초안이 함께 저장된다", async () => {
        await save(t);
        await t.notSee("다른 곳에서");
        const saved = await savedWorksheet(t);
        const approved = saved.problems.filter((problem) => problem.solution?.status === "approved").map((problem) => problem.number);
        await t.expect(JSON.stringify(approved) === JSON.stringify([t.approvedNumber]), `the server holds the approval of ${t.approvedNumber}번 only (got ${JSON.stringify(approved)})`);
        await t.expect(saved.problems.every((problem) => problem.solution), "the server holds a draft for every problem");
      });
    },
  },
  {
    id: "UC-E03",
    title: "일부 문항이 실패하면 만든 수와 못 만든 문항 목록·사유·열기가 보인다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      await t.step("실패할 문항이 섞인 문제지를 올려 확인하고 대상을 고른다", async () => {
        await startWorksheet(t, SAMPLE.mixed);
        await confirmAll(t);
        await chooseFrame(t, { audience: "중2-1" });
      });
      await t.step("해설을 만든다: 2문항을 만들고 1문항은 못 만들었다고 알린다", async () => {
        await generate(t);
        await t.see("2문항 해설을 만들었어요");
        await t.see("1문항은 만들지 못했어요.");
        await t.expect(await t.has("만들지 못한 문항 보기"), "the card offers 만들지 못한 문항 보기");
      });
      await t.step("만들지 못한 문항 보기: 번호·사유·열기가 보인다", async () => {
        await t.click("만들지 못한 문항 보기");
        const list = await t.page.evaluate(() => [...document.querySelectorAll(".job-missed li")].map((li) => li.innerText.replace(/\s+/g, " ").trim()));
        await t.expect(list.length === 1, `one problem is listed (got ${JSON.stringify(list)})`);
        await t.expect(/2번/.test(list[0]) && /제작 실패/.test(list[0]) && /열기/.test(list[0]), `the row names 2번, its reason and 열기 (got ${JSON.stringify(list[0])})`);
        const toggle = await t.find("만들지 못한 문항 접기");
        await t.expect(await toggle.evaluate((el) => el.getAttribute("aria-expanded") === "true"), "the toggle reports it is expanded");
      });
      await t.step("열기를 누르면 그 문항이 열리고 사유가 보인다", async () => {
        await t.click("열기", { roles: ".job-missed button" });
        await t.expect(await openedProblem(t) === "2번 문제", `2번 is open (got ${JSON.stringify(await openedProblem(t))})`);
        await t.see("해설을 만들지 못했어요");
        await t.see("해설을 만드는 중 문제가 생겼어요. 다시 만들어 보고, 되풀이되면 직접 쓰기로 작성해 주세요.");
        await t.expect(await t.has("다시 만들기") && await t.has("직접 쓰기"), "the opened problem offers 다시 만들기 and 직접 쓰기");
        await t.expect(await onScreen(t, ".solution-empty"), "the opened problem's failure is on screen, not below the fold");
      });
    },
  },
  {
    id: "UC-E04",
    title: "실패한 문항을 다시 만들거나 직접 쓰고, 직접 쓴 해설은 미검증으로 보인다",
    screens: ["desktop-light"],
    async run(t) {
      await t.step("한 문항이 실패하도록 해설을 만든다", async () => {
        await startWorksheet(t, "1. 방정식 2x + 3 = 11의 해를 구하시오.\n\n2. 실패하도록 만든 문항: x + 1 = 2를 푸시오.\n");
        await confirmAll(t);
        await chooseFrame(t, { audience: "중1-1" });
        await generate(t);
        await t.see("1문항 해설을 만들었어요");
      });
      await t.step("못 만든 2번을 연다", async () => {
        await openProblem(t, 2);
        await t.see("해설을 만들지 못했어요");
        await t.expect(await t.has("다시 만들기") && await t.has("직접 쓰기"), "2번 offers 다시 만들기 and 직접 쓰기");
      });
      await t.step("다시 만들기: 새 작업이 돌고 같은 사유로 다시 알린다", async () => {
        const started = [];
        const watch = (request) => { if (request.method() === "POST" && /\/api\/worksheets\/[^/]+\/generate$/.test(request.url())) started.push(request); };
        t.page.on("request", watch);
        await t.click("다시 만들기");
        await t.waitFor(async () => started.length > 0 && /해설을 만들지 못했어요/.test(await t.text()) && !(await t.text()).includes("해설을 만들고 있어요…"), { timeout: 20_000, message: "the retry to finish" });
        t.page.off("request", watch);
        await t.expect(started.length === 1, `다시 만들기 started one new generation (got ${started.length})`);
        const body = started[0].postData() ?? await started[0].fetchPostData() ?? "{}";
        const ids = JSON.parse(body).problemIds ?? [];
        await t.expect(ids.length === 1, `the retry asks only for the missing problem (problemIds ${JSON.stringify(ids)})`);
        await t.expect(await openedProblem(t) === "2번 문제", "2번 stays open after the retry");
        await t.see("해설을 만드는 중 문제가 생겼어요. 다시 만들어 보고, 되풀이되면 직접 쓰기로 작성해 주세요.");
        const labels = await rail(t);
        await t.expect(labels[0]?.includes("검토할 초안"), `1번 keeps its draft (rail ${JSON.stringify(labels)})`);
      });
      await t.step("직접 쓰기로 풀이와 정답을 쓴다", async () => {
        await t.click("직접 쓰기");
        await t.see("정답을 적어 주세요.");
        await t.click("풀이 1 고치기");
        await t.fill("설명", "양변에서 1을 빼면 x = 1이다.");
        await t.click("완료");
        await t.click("정답 고치기");
        await t.fill("정답", "x = 1");
        await t.click("완료");
        await t.see("양변에서 1을 빼면 x = 1이다.");
        await t.see("고친 내용을 먼저 저장한 뒤 승인해 주세요.");
      });
      await t.step("저장하면 검토가 필요하다고 알리고 승인할 수 있다", async () => {
        await save(t);
        await t.see("자동 검산을 거치지 않았");
        const approve = await approveButton(t);
        await t.expect(approve && !approve.disabled, `the teacher-written explanation can be approved after review (got ${JSON.stringify(approve)})`);
        const saved = await savedWorksheet(t);
        const two = saved.problems[1].solution;
        await t.expect(two && two.model === null && !two.verification, `the server keeps it unverified (model ${two?.model}, verification ${two?.verification})`);
      });
      await t.step("직접 쓴 해설을 승인한다", async () => {
        await t.click("확인하고 이 문항 승인");
        await t.see("승인했어요");
      });
      await t.step("직접 쓴 해설의 머리에 미검증 표시가 있다", async () => {
        // DESIGN 5.5: "unverified (teacher-written) | 미검증" sits in the document header next to 검산됨/교차 확인됨.
        const header = await t.page.evaluate(() => document.querySelector(".solution-editor .solution-head")?.innerText.replace(/\s+/g, " ").trim() ?? "");
        await t.expect(/미검증/.test(header), `the teacher-written explanation's header carries 미검증 (header shows ${JSON.stringify(header)})`);
      });
    },
  },
  {
    id: "UC-E10",
    title: "실패한 문항은 작업이 끝나기 전에 사유와 함께 실패로 보인다",
    screens: ["desktop-light"],
    async run(t) {
      await t.step("글자가 깨진 문항과 오래 걸리는 문항을 올려 확인하고 대상을 고른다", async () => {
        await startWorksheet(t, SLOW_AND_UNREAD);
        await confirmAll(t);
        await chooseFrame(t, { audience: "중1-1" });
      });
      await t.step("만드는 중에 2번이 바로 실패로 바뀌고, 1번은 아직 만드는 중이다", async () => {
        await startGeneration(t);
        await t.waitFor(async () => (await rail(t)).includes("2번 문항, 글 확인 필요"), { timeout: 9_000, message: "2번 to show its failure" });
        await t.expect(await running(t), "the job is still running when 2번 shows its failure");
        const labels = await rail(t);
        await t.expect(labels[0] === "1번 문항, 만드는 중", `1번 is still being made (rail ${JSON.stringify(labels)})`);
        await t.see("1문항은 만들지 못했어요. 문항을 열면 사유가 보여요.");
      });
      await t.step("2번을 열면 끝나기 전에도 사유와 다음 할 일이 보인다", async () => {
        await openProblem(t, 2);
        await t.expect(await openedProblem(t) === "2번 문제", `2번 is open (got ${JSON.stringify(await openedProblem(t))})`);
        await t.see("해설을 만들지 못했어요");
        await t.see("문항 글을 제대로 읽지 못했어요. 수식과 조건이 원본과 같은지 비교해 고친 뒤 다시 만들어 주세요.");
        await t.notSee("완성되면 이 자리에 바로 나타나요");
        await t.expect(await t.has("직접 쓰기"), "2번 offers 직접 쓰기 while 1번 is still being made");
        await t.expect(await running(t), "the job is still running while 2번's reason is on screen");
      });
      await t.step("끝나면 결과 카드가 같은 사유를 요약하고, 목록도 같은 배지를 보인다", async () => {
        await t.waitFor(async () => (await t.text()).includes("1문항 해설을 만들었어요"), { timeout: 30_000, message: "the job to finish" });
        await t.see("1문항은 만들지 못했어요. 2번은 문항 글을 제대로 읽지 못했어요.");
        await t.click("만들지 못한 문항 보기");
        const list = await t.page.evaluate(() => [...document.querySelectorAll(".job-missed li")].map((li) => li.innerText.replace(/\s+/g, " ").trim()));
        await t.expect(list.length === 1 && /2번/.test(list[0]) && /글 확인 필요/.test(list[0]), `the row names 2번 and its reason (got ${JSON.stringify(list)})`);
        const labels = await rail(t);
        await t.expect(labels[0]?.includes("검토할 초안") && labels[1] === "2번 문항, 글 확인 필요", `the rail keeps the failure next to the draft (rail ${JSON.stringify(labels)})`);
      });
    },
  },
  {
    id: "UC-E11",
    title: "응답이 잠깐 끊긴 문항은 작업이 스스로 한 번 더 시도해 만든다",
    screens: ["desktop-light"],
    async run(t) {
      await t.step("응답이 한 번 끊길 문항이 섞인 문제지를 올려 확인하고 대상을 고른다", async () => {
        await startWorksheet(t, DROPPED_ONCE);
        await confirmAll(t);
        await chooseFrame(t, { audience: "중1-1" });
      });
      await t.step("작업이 끝나기 전에 2번을 한 번 더 시도한다고 알리고, 2번은 다시 만드는 중이다", async () => {
        await startGeneration(t);
        await t.waitFor(async () => (await t.text()).includes("1문항을 한 번 더 시도하고 있어요."), { timeout: 15_000, message: "the card to say it is trying 2번 again" });
        await t.expect(await running(t), "the job is still running while it tries again");
        const labels = await rail(t);
        await t.expect(labels[1] === "2번 문항, 만드는 중", `2번 is being made again, not failed (rail ${JSON.stringify(labels)})`);
        await t.notSee("문항을 열면 사유가 보여요");
      });
      await t.step("끝나면 두 문항 모두 초안이 있고, 만들지 못한 문항은 없다", async () => {
        await t.waitFor(async () => (await t.text()).includes("2문항 해설을 만들었어요"), { timeout: 30_000, message: "the job to finish with both drafts" });
        await t.notSee("만들지 못했어요");
        await t.expect(!(await t.has("만들지 못한 문항 보기")), "the finished card lists no missed problem");
        const labels = await rail(t);
        await t.expect(labels.length === 2 && labels.every((label) => label.includes("검토할 초안")), `both problems have a draft (rail ${JSON.stringify(labels)})`);
        const saved = await savedWorksheet(t);
        await t.expect(saved.problems.every((problem) => problem.solution), "both drafts are saved on the server");
      });
    },
  },
  {
    id: "UC-E05",
    title: "증명 문항은 단계 체크리스트를 다 체크해야 승인할 수 있다",
    screens: ["desktop-light"],
    async run(t) {
      const items = ["1단계: 근거와 논리가 맞다", "2단계: 근거와 논리가 맞다", "3단계: 근거와 논리가 맞다"];
      const tick = (item) => t.click(item, { roles: ".proof-review input[type=checkbox]" });
      await t.step("증명 문항의 해설을 만든다", () => drafted(t, "1. 삼각형의 세 내각의 합이 180도임을 증명하시오.\n", { audience: "중2-2" }));
      await t.step("단계 체크리스트가 보이고 승인은 잠겨 있다", async () => {
        await t.see("증명 단계 확인");
        for (const item of items) await t.expect(await t.has(item, { roles: ".proof-review input[type=checkbox]" }), `checklist item ${item}`);
        const approve = await approveButton(t);
        await t.expect(approve?.disabled, "승인 is disabled before any step is checked");
      });
      await t.step("두 단계만 체크하면 아직 승인할 수 없다", async () => {
        await tick(items[0]);
        await tick(items[1]);
        const approve = await approveButton(t);
        await t.expect(approve?.disabled, "승인 stays disabled with one step unchecked");
      });
      await t.step("마지막 단계까지 체크하면 승인할 수 있다", async () => {
        await tick(items[2]);
        const approve = await approveButton(t);
        await t.expect(approve && !approve.disabled, "승인 is enabled once every step is checked");
        await t.click("확인하고 이 문항 승인");
        await t.see("승인했어요");
        const locked = await t.page.evaluate(() => [...document.querySelectorAll(".proof-review input[type=checkbox]")].every((input) => input.checked && input.disabled));
        await t.expect(locked, "the approved checklist stays checked and locked");
      });
      await t.step("저장하고 새로고침해도 체크와 승인이 남는다", async () => {
        await save(t);
        await t.page.reload({ waitUntil: "domcontentloaded" });
        await t.settle();
        await t.see("승인했어요", { timeout: 10_000 });
        const checked = await t.page.evaluate(() => [...document.querySelectorAll(".proof-review input[type=checkbox]")].map((input) => input.checked));
        await t.expect(checked.length === 3 && checked.every(Boolean), `every proof step is still checked (got ${JSON.stringify(checked)})`);
      });
    },
  },
  {
    id: "UC-E06",
    title: "그래프 문항은 해설에 그래프 그림이 보이고 대체 글이 있다",
    screens: ["desktop-light", "phone-dark"],
    async run(t) {
      await t.step("그래프 문항의 해설을 만든다", () => drafted(t, "1. 이차함수 y=x^2-4x+3의 그래프의 꼭짓점을 구하시오.\n", { audience: "중3-1" }));
      await t.step("해설에 그래프 그림이 그려진다", async () => {
        await t.waitFor(() => t.page.evaluate(() => {
          const img = document.querySelector(".solution-block.block-figure img.doc-figure");
          return Boolean(img?.complete && img.naturalWidth > 0);
        }), { message: "the graph image to load" });
        await t.notSee("그림을 그리지 못했어요");
        const figure = await t.page.evaluate(() => {
          const img = document.querySelector(".solution-block.block-figure img.doc-figure");
          img.scrollIntoView({ block: "center" });
          const rect = img.getBoundingClientRect();
          const column = img.closest(".solution-editor").getBoundingClientRect();
          return { alt: img.getAttribute("alt") ?? "", width: rect.width, height: rect.height, inside: rect.left >= column.left - 1 && rect.right <= column.right + 1 };
        });
        await t.expect(figure.width > 100 && figure.height > 60, `the graph is drawn at a readable size (${Math.round(figure.width)}x${Math.round(figure.height)})`);
        await t.expect(figure.inside, "the graph fits the editor column");
        await t.expect(/그래프/.test(figure.alt) && !/\\|\$/.test(figure.alt), `the graph says what it shows (alt ${JSON.stringify(figure.alt)})`);
        await t.see("풀이로 구한 함수식에서 그린 그래프예요.");
      });
    },
  },
  {
    id: "UC-E07",
    title: "만드는 중에 새로고침해도 진행이 다시 붙거나 결과가 남아 있다",
    screens: ["desktop-light"],
    async run(t) {
      const count = 40;
      await t.step("40문항을 올려 확인하고 대상을 고른다", async () => {
        await startWorksheet(t, many(count));
        await confirmAll(t);
        await chooseFrame(t, { audience: "중1-1" });
      });
      await t.step("만들기를 시작하고 진행 중에 새로고침한다", async () => {
        await startGeneration(t);
        await t.waitFor(async () => { const now = await progress(t); return Boolean(now && now.done >= 1); }, { message: "a first problem to finish" });
        const before = await progress(t);
        await t.expect(before.done < count, `the job is still running before the reload (got ${JSON.stringify(before)})`);
        await t.expect(new URL(t.page.url()).searchParams.has("worksheet"), "the address names the worksheet");
        t.beforeReload = before.done;
        let prompt = null;
        t.page.once("dialog", (dialog) => { prompt = dialog.message() || dialog.type(); dialog.accept(); });
        await t.page.reload({ waitUntil: "domcontentloaded" });
        // Requests cut off by the reload never report finished/failed, so the harness would wait out its 15 s settle
        // on every later step; the old page's requests are gone, so forget them (harness limitation, see report).
        t.inflight.clear();
        await t.settle();
        await t.expect(prompt === null, `reloading asked nothing (a leave prompt means unsaved state: ${prompt})`);
      });
      await t.step("같은 해설지가 열리고 진행 카드가 다시 붙는다", async () => {
        await t.waitFor(async () => /해설을 만들고 있어요…|해설을 만들었어요|검토할 초안/.test(await t.text()), { message: "the worksheet to reopen with its job or results" });
        await t.notSee("새 문제지를 올려 주세요");
        const saved = await savedWorksheet(t);
        const job = saved.jobId ? (await t.api("GET", `/api/jobs/${encodeURIComponent(saved.jobId)}`)).json : null;
        const now = await progress(t);
        // The job card is only shown again for a job still under way at reopen (useWorkspace.open); a finished job leaves
        // its drafts. While the server still runs it, the screen must say so.
        if (job && (job.state === "running" || job.state === "queued")) {
          await t.expect(now !== null || (await t.text()).includes(`${count}문항 해설을 만들었어요`), `the server job is ${job.state} (${job.completed}/${job.total}) but no progress card is shown`);
        }
        if (now) await t.expect(now.total === count && now.done >= t.beforeReload, `the reattached card keeps counting (before ${t.beforeReload}, now ${JSON.stringify(now)})`);
      });
      await t.step("끝나면 결과가 보이고 모든 문항에 초안이 있다", async () => {
        await t.waitFor(async () => !(await t.text()).includes("해설을 만들고 있어요…"), { timeout: 60_000, message: "the job to finish" });
        if (!(await t.has("해설 편집", { partial: true, roles: ".stage-nav button[aria-current=step]" }))) await t.click("해설 편집", { partial: true, roles: ".stage-nav button" });
        await t.waitFor(async () => (await rail(t)).filter((label) => label.includes("검토할 초안")).length === count,
          { timeout: 10_000, message: `${count} drafts in the rail` });
        const saved = await savedWorksheet(t);
        await t.expect(saved.problems.length === count && saved.problems.every((problem) => problem.solution), "the server holds a draft for every problem");
      });
    },
  },
  {
    id: "UC-E08",
    title: "작업 알림을 닫아도 키보드 초점이 사라지지 않는다",
    screens: ["desktop-light"],
    async run(t) {
      await t.step("해설을 만든다", () => drafted(t, SAMPLE.single, { audience: "중1-1" }));
      await t.step("키보드로 작업 알림 닫기를 누른다", async () => {
        const close = await t.find("작업 알림 닫기");
        await close.focus();
        await t.focusIs("작업 알림 닫기");
        await t.press("Enter");
        await t.notSee("1문항 해설을 만들었어요");
        await t.focusNotLost();
      });
      await t.step("Tab을 누르면 화면 처음이 아니라 이어서 움직인다", async () => {
        await t.press("Tab");
        const at = await t.page.evaluate(() => document.activeElement?.className ?? "");
        await t.expect(!/skip-link/.test(at), "Tab after closing does not restart from the skip link");
      });
    },
  },
  {
    id: "UC-E09",
    title: "그림 조건을 확인하지 않은 문항도 해설이 만들어지고, 조건을 확인해야 승인할 수 있다",
    screens: ["desktop-light"],
    async run(t) {
      await t.step("스캔을 읽어 그림 조건이 있는 문항을 만들고, 그림 조건은 확인하지 않은 채 문항만 확인한다", async () => {
        await t.openApp();
        await t.upload(t.file("e09-scan.png", scanPng()));
        await t.see("스캔한 쪽 읽기", { timeout: 15_000 });
        await t.click("스캔한 쪽 읽기");
        await t.see("문제지 1쪽을 읽었어요", { timeout: 30_000 });
        await confirmAll(t);
        await chooseFrame(t, { audience: "중1-1" });
        await t.see("그림에서 읽은 조건을 아직 확인하지 않은 문항이 있어요");
        await t.see("3번은 해설을 만들지만");
        await t.notSee("이번 제작에서 빠져요");
      });
      await t.step("해설을 만들면 그림 문항에도 초안이 생기고, 승인은 잠겨 있다", async () => {
        await generate(t);
        await t.see("3문항 해설을 만들었어요");
        await openProblem(t, 3);
        await t.see("그림에서 읽은 조건을 확인해야 승인할 수 있어요");
        const approve = await approveButton(t);
        await t.expect(approve?.disabled === true, "the approve button is locked while the facts are unconfirmed");
      });
      await t.step("그림 조건 확인으로 가서 조건을 확인하면 승인할 수 있다", async () => {
        await t.click("그림 조건 확인으로");
        await t.see("그림 조건");
        await t.click("그림과 비교했고, 조건이 맞아요", { roles: "input[type=checkbox]" });
        await t.see("그림 확인됨");
        await t.click("해설 편집", { partial: true, roles: ".stage-nav button" });
        await openProblem(t, 3);
        await t.notSee("그림에서 읽은 조건을 확인해야 승인할 수 있어요");
        await t.click("확인하고 이 문항 승인");
        await t.see("승인했어요");
        await save(t);
        const saved = await savedWorksheet(t);
        const third = saved.problems.find((p) => p.number === "3");
        await t.expect(third?.solution?.status === "approved" && third.solution.unconfirmedFigureFacts === false,
          `the server accepted the approval once the facts were confirmed (${JSON.stringify(third?.solution?.status)})`);
      });
    },
  },
];
