// Shared setups: the steps many use cases need before the part they check. Each goes through the screen the way a
// teacher would; none of them writes to the API directly.

export const SAMPLE = {
  /** Three problems the offline generator solves, one figure (그래프/꼭짓점) problem. */
  basic: "1. 방정식 2x + 3 = 11의 해를 구하시오.\n\n2. 이차방정식 x^2 - 5x + 6 = 0의 두 근을 구하시오.\n\n3. 이차함수 y=x^2-4x+3의 그래프의 꼭짓점을 구하시오.\n",
  /** One problem the offline generator refuses ('실패') and one proof ('증명'). */
  mixed: "1. 방정식 2x + 3 = 11의 해를 구하시오.\n\n2. 실패하도록 만든 문항: x + 1 = 2를 푸시오.\n\n3. 삼각형의 세 내각의 합이 180도임을 증명하시오.\n",
  single: "1. 방정식 2x + 3 = 11의 해를 구하시오.\n",
};

/** Opens the app and uploads a text worksheet; ends on 문항 확인. */
export async function startWorksheet(t, text = SAMPLE.basic, name = "worksheet.txt") {
  await t.openApp();
  await t.uploadText(name, text);
}

/** Marks every problem confirmed through the screen. */
export async function confirmAll(t) {
  if (await t.has("문항 모두 확인", { partial: true })) {
    await t.click("문항 모두 확인", { partial: true });
    await t.click("모두 확인으로 표시");
  } else {
    while (await t.has("확인 필요", { partial: true, roles: ".problem-tile, .problem-item" })) {
      const tile = await t.find("확인 필요", { partial: true, roles: ".problem-tile, .problem-item" });
      await (t.touch ? tile.tap() : tile.click());
      await t.settle();
      if (await t.has("확인하고 다음 문항으로")) await t.click("확인하고 다음 문항으로");
      else await t.click("확인 완료");
    }
  }
  await t.see("확인 완료");
}

export async function save(t) {
  if (await t.has("저장") || await t.has("메뉴 열기")) {
    if (/저장됨/.test(await t.saveState())) return;
    await t.click("저장");
    await t.waitFor(async () => /저장됨/.test(await t.saveState()), { message: "저장됨" });
  }
}

/** Renames the open worksheet through its title button and waits until the heading shows the title and it is saved. */
export async function rename(t, title) {
  const current = await t.page.$eval(".title-button", (el) => el.textContent.trim());
  await t.click(current, { roles: ".title-button" });
  await t.fill("해설지 제목", title);
  await t.press("Enter");
  await t.waitFor(async () => (await t.page.$eval("h1", (el) => el.textContent.trim()).catch(() => "")) === title && /저장됨/.test(await t.saveState()),
    { message: `title ${title} saved` });
}

/** Saves and checks that the header then reads 저장됨. */
export async function savedNow(t) {
  await save(t);
  await t.expect(/저장됨/.test(await t.saveState()), `save state is ${JSON.stringify(await t.saveState())}`);
}

/** Opens the frame stage, picks an audience and a frame. */
export async function chooseFrame(t, { audience = "중1-1", frame = null } = {}) {
  await t.click("해설지 양식", { partial: true, roles: ".stage-nav button" });
  await t.see("해설 대상");
  const select = await t.page.waitForSelector("select");
  const value = await select.evaluate((el, label) => [...el.options].find((option) => option.textContent.trim() === label)?.value ?? "", audience);
  if (!value) throw new Error(`audience ${audience} not offered`);
  await select.select(value);
  await t.settle();
  if (frame) await t.click(frame, { partial: true, roles: "label.frame-option, input[type=radio]" });
}

/** Starts generation and waits for the job card to finish. */
export async function generate(t, { timeout = 60_000 } = {}) {
  await t.click("해설 만들기", { partial: true, roles: "button" });
  await t.waitFor(async () => !(await t.text()).includes("해설을 만들고 있어요…") && /해설을 만들었어요|해설을 만들지 못했어요/.test(await t.text()),
    { timeout, message: "generation job to finish" });
}

/** Approves every drafted problem from the document stage, problem by problem. */
export async function approveAll(t) {
  for (let guard = 0; guard < 20; guard += 1) {
    if (await t.has("확인하고 이 문항 승인")) {
      await t.click("확인하고 이 문항 승인");
      continue;
    }
    if (await t.has("다음 검토할 문항")) {
      await t.click("다음 검토할 문항");
      continue;
    }
    break;
  }
}

/** approveAll returns at once when the editor has not painted the first draft yet (it does not wait), so this
    waits for an approve button first and then checks that every problem in the rail reads 승인됨. */
export async function approveEverything(t) {
  await t.waitFor(() => t.has("확인하고 이 문항 승인"), { message: "a draft to approve", timeout: 15_000 });
  await approveAll(t);
  const pending = await t.page.evaluate(() => [...document.querySelectorAll(".problem-rail .problem-item")]
    .map((item) => item.getAttribute("aria-label") ?? "").filter((label) => !label.includes("승인됨")));
  await t.expect(pending.length === 0, `every problem is approved (still pending: ${pending.join("; ")})`);
}

/** Sign up → upload → confirm → frame → generate, ending on 해설 편집 with drafts. */
export async function drafted(t, text = SAMPLE.basic, options = {}) {
  await startWorksheet(t, text);
  await confirmAll(t);
  await chooseFrame(t, options);
  await generate(t);
}
