// L. 모든 화면에 걸친 것 (docs/product/USE_CASES.md §3.L)
import { approveAll, chooseFrame, confirmAll, generate, save } from "../lib/flows.mjs";

/** The name the keyboard focus is on, read the way a screen reader would. */
const focusName = (t) => t.page.evaluate(() => {
  const el = document.activeElement;
  if (!el || el === document.body) return "";
  return (el.getAttribute("aria-label") || el.labels?.[0]?.textContent || el.textContent || "").replace(/\s+/g, " ").trim();
});

/** Moves the focus with Tab until it is on a control whose name contains `name` (staying put if it already is);
    fails after `max` presses. */
async function tabTo(t, name, max = 80) {
  for (let n = 0; n <= max; n += 1) {
    if (n > 0) await t.page.keyboard.press("Tab");
    const got = await focusName(t);
    if (typeof name === "string" ? got.includes(name) : name.test(got)) {
      const ring = await t.page.evaluate(() => {
        const style = getComputedStyle(document.activeElement);
        return style.outlineStyle !== "none" && Number.parseFloat(style.outlineWidth) >= 2 || style.boxShadow !== "none";
      });
      await t.expect(ring, `focus ring is visible on ${JSON.stringify(got)}`);
      return;
    }
  }
  throw new Error(`Tab never reached ${JSON.stringify(String(name))} in ${max} presses`);
}

/** Starts from the built-in sample worksheet (UC-M01), which needs no file chooser. */
async function startSample(t) {
  await t.openApp();
  await t.click("예제 문제지로 해 볼게요");
  await t.see("문항 확인", { timeout: 15_000 });
}

export default [
  {
    id: "UC-L01",
    title: "키보드만으로 첫 해설지를 끝낸다",
    screens: ["desktop-light"],
    async run(t) {
      await t.openApp();
      await t.step("Tab으로 예제 문제지를 고르고 Enter", async () => {
        await tabTo(t, "예제 문제지로 해 볼게요");
        await t.press("Enter");
        await t.see("남은 4문항 모두 확인", { timeout: 15_000 });
      });
      await t.step("남은 문항 모두 확인을 키보드로", async () => {
        await tabTo(t, "문항 모두 확인");
        await t.press("Enter");
        await t.see("남은 문항을 모두 확인할까요?");
        await tabTo(t, "모두 확인으로 표시", 6);
        await t.press("Enter");
        await t.see("확인 완료");
      });
      await t.step("해설지 양식으로 가서 대상을 고른다", async () => {
        await tabTo(t, "해설지 양식 선택");
        await t.press("Enter");
        await t.see("해설 대상");
        await tabTo(t, "해설 대상");
        // Headless Chrome does not drive a native select's popup from the keyboard, and the Korean option names
        // cannot be typed ahead without an IME. Reaching the field by Tab (with its focus ring) is what is checked;
        // the value is then picked through the same element.
        const value = await t.page.$eval("select", (el) => [...el.options].find((option) => option.textContent.trim() === "중3-1")?.value ?? "");
        await t.page.select("select", value);
        await t.settle();
        const picked = await t.page.$eval("select", (el) => el.selectedOptions[0]?.textContent ?? "");
        await t.expect(picked === "중3-1", `audience picked, got ${JSON.stringify(picked)}`);
        await t.focusIs("해설 대상");
      });
      await t.step("해설 만들기를 Enter로", async () => {
        await tabTo(t, /해설 만들기/);
        await t.press("Enter");
        await t.waitFor(async () => /해설을 만들었어요/.test(await t.text()), { timeout: 60_000, message: "drafts" });
      });
      await t.step("승인을 Space로, 다음 문항으로 이동", async () => {
        for (let n = 0; n < 4; n += 1) {
          await tabTo(t, "확인하고 이 문항 승인", 120);
          await t.press("Space");
          if (n < 3) {
            await tabTo(t, "다음 검토할 문항", 10);
            await t.press("Enter");
          }
        }
        await t.focusNotLost();
      });
      await t.step("Ctrl/Cmd+S로 저장", async () => {
        await t.page.keyboard.down(process.platform === "darwin" ? "Meta" : "Control");
        await t.page.keyboard.press("s");
        await t.page.keyboard.up(process.platform === "darwin" ? "Meta" : "Control");
        await t.waitFor(async () => /저장됨/.test(await t.saveState()), { message: "저장됨" });
      });
    },
  },
  {
    id: "UC-L02",
    title: "휴대폰에서 메뉴를 열고 닫는다",
    screens: ["phone-light", "phone-dark"],
    allScreens: false,  // wide screens show the navigation itself; there is no 메뉴 열기 to press
    async run(t) {
      await t.openApp();
      await t.step("메뉴 열기", async () => {
        const menu = await t.find("메뉴 열기");
        await menu.tap();
        await t.settle();
        await t.see("내 데이터");
        const inside = await t.page.evaluate(() => Boolean(document.activeElement?.closest(".workspace-nav")));
        await t.expect(inside, "focus moves into the opened menu");
      });
      await t.step("Esc로 닫으면 메뉴 버튼으로 초점이 돌아온다", async () => {
        await t.press("Escape");
        const open = await t.page.evaluate(() => document.querySelector(".workspace-nav")?.classList.contains("open"));
        await t.expect(!open, "Escape closes the menu");
        await t.focusIs("메뉴 열기");
      });
      await t.step("배경을 눌러 닫는다", async () => {
        await (await t.find("메뉴 열기")).tap();
        await t.settle();
        const scrim = await t.page.waitForSelector(".nav-scrim");
        const box = await scrim.boundingBox();
        await t.page.touchscreen.tap(box.x + box.width - 8, box.y + box.height / 2);
        await t.settle();
        const open = await t.page.evaluate(() => document.querySelector(".workspace-nav")?.classList.contains("open"));
        await t.expect(!open, "tapping the scrim closes the menu");
      });
    },
  },
  {
    id: "UC-L03",
    title: "주요 화면을 어두운 테마로 본다",
    screens: ["desktop-dark", "phone-dark"],
    async run(t) {
      await t.step("예제 문제지로 시작", () => startSample(t));
      await t.step("문항 확인 완료", () => confirmAll(t));
      await t.step("양식", () => chooseFrame(t, { audience: "중3-1" }));
      await t.step("해설 편집", () => generate(t));
      await t.step("미리보기", async () => {
        await approveAll(t);
        await save(t);
        await t.click("미리보기", { roles: "button, [role=tab], [role=radio], input[type=radio]" });
      });
      await t.step("내 해설 스타일", async () => {
        await t.click("내 해설 스타일");
        await t.see("설명 세밀도");
      });
      await t.step("내 데이터", async () => {
        await t.click("내 데이터");
        await t.see("내 데이터 내려받기");
      });
    },
  },
  {
    id: "UC-L04",
    title: "서버가 꺼졌다 켜져도 고친 내용을 잃지 않는다",
    screens: ["desktop-light"],
    async run(t) {
      await startSample(t);
      await save(t);
      await t.step("문항을 모두 확인한다(저장 전)", async () => {
        await t.click("남은 4문항 모두 확인");
        await t.click("모두 확인으로 표시");
        await t.see("저장하지 않은 변경");
      });
      await t.step("서버가 꺼진 채 저장한다", async () => {
        await t.server.kill();
        await t.click("저장");
        await t.see("서버에 연결하지 못했어요");
        await t.see("4 / 4 확인");
      });
      await t.step("서버가 켜지면 다시 저장된다", async () => {
        await t.server.restart();
        await t.click("닫기").catch(() => {});
        await t.click("저장");
        await t.waitFor(async () => /저장됨/.test(await t.saveState()), { message: "저장됨 after restart" });
      });
      await t.step("새로고침해도 확인한 상태가 남는다", async () => {
        await t.page.reload();
        await t.settle();
        await t.see("4 / 4 확인", { timeout: 10_000 });
      });
    },
  },
  {
    id: "UC-L05",
    title: "긴 제목·문항 30개·긴 문항 글에서도 화면이 버틴다",
    screens: ["desktop-light", "phone-light", "zoom200-light"],
    async run(t) {
      await t.openApp();
      const longLine = "다음 조건을 모두 만족시키는 실수 x의 값의 범위를 구하시오. ".repeat(8).trim();
      const problems = Array.from({ length: 30 }, (_, n) => `${n + 1}. ${n === 0 ? longLine : `방정식 ${n + 2}x + 3 = ${2 * n + 7}의 해를 구하시오.`}`).join("\n\n");
      await t.step("문항 30개를 올린다", async () => {
        await t.uploadText("long.txt", `${problems}\n`);
        await t.see("남은 30문항 모두 확인");
      });
      await t.step("하나씩 보기에서 긴 문항", async () => {
        await t.click("하나씩", { roles: "input[type=radio], [role=radio], label" });
        const text = await t.page.$eval("textarea", (el) => el.value);
        await t.expect(text.startsWith("다음 조건을 모두 만족시키는"), `the long problem is in the editor, got ${JSON.stringify(text.slice(0, 30))}`);
      });
      await t.step("제목을 120자로", async () => {
        await t.click("해설지", { partial: true, roles: ".title-button" });
        await t.fill("해설지 제목", "중학교 3학년 1학기 기말고사 대비 ".repeat(8).slice(0, 120));
        await t.press("Enter");
      });
      await t.step("해설지 목록과 메뉴", async () => {
        if (await t.has("메뉴 열기")) {
          await (await t.find("메뉴 열기")).click();
          await t.settle();
        }
        await t.see("중학교 3학년 1학기");
      });
    },
  },
  {
    id: "UC-L06",
    title: "느린 연결에서 두 번 눌러도 요청은 한 번만 간다",
    screens: ["desktop-light"],
    async run(t) {
      const session = await t.page.createCDPSession();
      const slow = () => session.send("Network.emulateNetworkConditions", { offline: false, latency: 1200, downloadThroughput: -1, uploadThroughput: -1 });
      const posts = [];
      t.page.on("request", (request) => { if (request.method() === "POST") posts.push(new URL(request.url()).pathname); });
      await t.openApp();
      await t.step("예제 문제지를 두 번 누른다", async () => {
        await session.send("Network.enable");
        await slow();
        const sample = await t.find("예제 문제지로 해 볼게요");
        await sample.click();
        await sample.click().catch(() => {});
        await t.see("문항 확인", { timeout: 20_000 });
        const created = posts.filter((path) => path === "/api/worksheets").length;
        await t.expect(created === 1, `one worksheet created, got ${created}`);
      });
    },
  },
  {
    id: "UC-L08",
    title: "테마를 바꾸면 바로 적용되고 새로고침 뒤에도 남는다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      await t.openApp();
      await t.step("어둡게를 고른다", async () => {
        await t.click("어둡게", { roles: "input[type=radio], label" });
        const theme = await t.page.evaluate(() => document.documentElement.dataset.theme);
        await t.expect(theme === "dark", `html[data-theme] is dark, got ${theme}`);
      });
      await t.step("새로고침", async () => {
        await t.page.reload();
        await t.settle();
        const theme = await t.page.evaluate(() => document.documentElement.dataset.theme);
        await t.expect(theme === "dark", `dark survives a reload, got ${theme}`);
      });
    },
  },
  {
    id: "UC-L09",
    title: "AI 에이전트가 연결되지 않았을 때 연결 방법을 찾는다",
    screens: ["desktop-light", "phone-light", "phone-dark"],
    agent: false,  // the offline server starts with no agent connected, as before `./ft up`
    async run(t) {
      await t.step("연결되지 않은 상태가 위쪽에 보인다", async () => {
        await t.openApp();
        await t.find("에이전트 연결 안 됨");
        await t.notSee(/연결됨/);
      });
      await t.step("눌러서 연결 방법을 연다", async () => {
        await t.click("에이전트 연결 안 됨");
        await t.see("./ft up");
        await t.see("./ft worker");
        await t.see("해설 만들어 줘");
        const state = await t.page.evaluate(() => {
          const panel = document.querySelector(".agent-help");
          const box = panel?.getBoundingClientRect();
          return {
            expanded: document.querySelector(".agent-missing")?.getAttribute("aria-expanded"),
            focused: Boolean(panel?.contains(document.activeElement)),
            inside: Boolean(box) && box.left >= 0 && box.right <= window.innerWidth,
          };
        });
        await t.expect(state.expanded === "true", "the button says the help is open");
        await t.expect(state.focused, "the keyboard moves into the help");
        await t.expect(state.inside, "the help stays inside the window");
      });
      await t.step("Esc로 닫으면 버튼으로 초점이 돌아온다", async () => {
        await t.press("Escape");
        await t.notSee("./ft up");
        await t.focusIs("에이전트 연결 안 됨");
      });
    },
  },
];
