// H. 승인·미리보기·내보내기 (docs/product/USE_CASES.md §3.H)
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { approveEverything, drafted, rename, SAMPLE, save } from "../lib/flows.mjs";
import { problemList, savedWorksheet, worksheetId } from "../lib/screen.mjs";
import { ROOT } from "../lib/server.mjs";

const PYTHON = existsSync(join(ROOT, "server/.venv/bin/python")) ? join(ROOT, "server/.venv/bin/python") : "python3";

/** The text layer of a PDF (pypdfium2 from the server's venv), so the test reads what a teacher would print. */
function pdfText(path) {
  const script = "import sys, pypdfium2 as p\nd = p.PdfDocument(sys.argv[1])\nprint('\\n'.join(d[i].get_textpage().get_text_range() for i in range(len(d))))";
  return execFileSync(PYTHON, ["-c", script, path], { encoding: "utf8" }).replace(/\s+/g, " ");
}

/** The entries of a ZIP container (DOCX, HWPX). */
function zipNames(path) {
  return execFileSync(PYTHON, ["-c", "import sys, zipfile\nprint('\\n'.join(zipfile.ZipFile(sys.argv[1]).namelist()))", path], { encoding: "utf8" }).split("\n").filter(Boolean);
}

const PK = "504b0304";
const hex = (head) => Buffer.from(head).toString("hex");

const editionChecked = (t, scope) => t.page.evaluate((scope) => {
  const radio = [...document.querySelectorAll(`${scope} input[type=radio]`)].find((input) => input.checked);
  return radio?.labels?.[0]?.textContent.trim() ?? null;
}, scope);

const menuOpen = (t) => t.page.evaluate(() => Boolean(document.querySelector("[role=menu][aria-label='내보내기']")));

/** What the open export menu shows: its items (name, disabled), the note, where focus is, and its box. */
const exportMenu = (t) => t.page.evaluate(() => {
  const menu = document.querySelector("[role=menu][aria-label='내보내기']");
  if (!menu) return null;
  const rect = menu.getBoundingClientRect();
  return {
    items: [...menu.querySelectorAll("[role=menuitem]")].map((item) => ({ name: item.getAttribute("aria-label") ?? item.textContent.trim(), disabled: item.disabled })),
    note: menu.querySelector(".menu-note")?.textContent.replace(/\s+/g, " ").trim() ?? "",
    focusInside: menu.contains(document.activeElement),
    box: { left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom, vw: innerWidth, vh: innerHeight },
  };
});

async function openExportMenu(t) {
  await t.click("내보내기", { roles: "button[aria-haspopup=menu]" });
  await t.waitFor(() => menuOpen(t), { message: "export menu to open", timeout: 3000 });
}

/** The PDF currently in the preview frame, saved next to the screenshots, as text. */
async function previewText(t, name) {
  const base64 = await t.page.evaluate(async () => {
    const frame = document.querySelector("iframe.pdf-preview-frame");
    const bytes = new Uint8Array(await (await fetch(frame.src.split("#")[0])).arrayBuffer());
    let binary = "";
    for (let at = 0; at < bytes.length; at += 0x8000) binary += String.fromCharCode(...bytes.subarray(at, at + 0x8000));
    return btoa(binary);
  });
  const path = t.file(name, Buffer.from(base64, "base64"));
  await t.expect(readFileSync(path).subarray(0, 4).toString() === "%PDF", "the preview frame holds a PDF");
  return pdfText(path);
}

const previewSrc = (t) => t.page.evaluate(() => document.querySelector("iframe.pdf-preview-frame")?.src ?? null);

async function waitPreview(t, previous = null) {
  await t.waitFor(async () => {
    const src = await previewSrc(t);
    return Boolean(src && src !== previous) && !(await t.page.evaluate(() => Boolean(document.querySelector(".pdf-loading"))));
  }, { timeout: 30_000, message: "the PDF preview to load" });
}

/** The export copy shared by the menu and the preview toolbar (src/saas.ts exportNote). */
const NONE_APPROVED = "승인한 문항이 없어 아직 내보낼 수 없어요.";

/** The preview toolbar's PDF로 내보내기: whether it is off and which line it names as its description. */
const previewExport = (t) => t.page.evaluate(() => {
  const button = document.querySelector(".pdf-toolbar button[aria-label='PDF로 내보내기']");
  return { disabled: Boolean(button?.disabled), describedBy: button?.getAttribute("aria-describedby") ?? null };
});

const toastText = (t) => t.page.evaluate(() => [...document.querySelectorAll(".toast")].map((el) => el.textContent.trim()).join(" "));

export default [
  {
    id: "UC-H01",
    title: "승인한 문항이 없으면 형식이 잠기고 이유가 보이며, 일부만 승인하면 나머지 문항은 해설 없이 내보낸다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      await t.step("해설을 만들어 둔다(아직 승인 전)", () => drafted(t, SAMPLE.basic, { audience: "중3-1" }));
      await t.step("내보내기 메뉴를 연다", async () => {
        await openExportMenu(t);
        const menu = await exportMenu(t);
        await t.expect(menu.items.length === 4, `four formats are listed (${JSON.stringify(menu.items)})`);
        await t.expect(menu.items.every((item) => item.disabled), `every format is locked with no approved problem (${JSON.stringify(menu.items)})`);
        await t.expect(menu.note.includes(NONE_APPROVED), `the menu says why: ${JSON.stringify(menu.note)}`);
        await t.expect(await t.has("확인할 문항 보기"), "the menu offers the way to the problems to approve");
        await t.expect(menu.focusInside, "the keyboard focus is inside the open menu, so Escape reaches it");
        const { box } = menu;
        await t.expect(box.left >= 0 && box.right <= box.vw + 1 && box.top >= 0 && box.bottom <= box.vh + 1, `the menu stays on screen (${JSON.stringify(box)})`);
      });
      await t.step("잠긴 PDF를 눌러도 아무것도 내려오지 않는다", async () => {
        await t.click("PDF 인쇄용", { force: true });
        await t.expect(await menuOpen(t), "the menu stays open on a locked item");
        await t.expect(!(await toastText(t)).includes("내려받았어요"), "no download toast");
      });
      await t.step("Esc로 메뉴를 닫는다", async () => {
        await t.press("Escape");
        await t.expect(!(await menuOpen(t)), "Escape closes the export menu");
        await t.focusIs("내보내기");
      });
      await t.step("다시 열고 확인할 문항 보기로 간다", async () => {
        await openExportMenu(t);
        await t.click("확인할 문항 보기");
        await t.expect(!(await menuOpen(t)), "the menu closes");
        const current = await t.page.evaluate(() => document.querySelector(".problem-rail [aria-current=true]")?.getAttribute("aria-label") ?? "");
        await t.expect(current.startsWith("1번 문항") && current.includes("검토할 초안"), `the first problem to approve is selected (${current})`);
        await t.see("확인하고 이 문항 승인");
      });
      // QA 2026-11-08: one problem without an approved explanation held back PDF, 한글 and Word entirely.
      await t.step("1번만 승인하고 저장한다", async () => {
        await t.click("확인하고 이 문항 승인");
        await t.see("승인했어요");
        await save(t);
      });
      await t.step("메뉴가 해설 없이 실릴 문항 수를 먼저 말한다", async () => {
        await openExportMenu(t);
        const menu = await exportMenu(t);
        await t.expect(menu.items.every((item) => !item.disabled), `every format opens with one approved problem (${JSON.stringify(menu.items)})`);
        await t.expect(menu.note.includes("아직 승인하지 않은 2문항은 해설 없이 문제만 실려요."), `the menu says what the file leaves out: ${JSON.stringify(menu.note)}`);
      });
      await t.step("PDF에는 1번만 해설이 실리고 2·3번은 해설 없음으로 문제만 실린다", async () => {
        const file = await t.download(() => t.click("PDF 인쇄용"));
        await t.expect(file.head.subarray(0, 4).toString() === "%PDF", `PDF bytes (${hex(file.head)})`);
        const text = pdfText(file.path);
        await t.expect((text.match(/해설 없음/g) ?? []).length === 2, `two problems print as 해설 없음: ${JSON.stringify(text.slice(0, 400))}`);
        await t.expect(!text.includes("승인 전 미리보기"), "the file is not a preview");
        await t.expect(text.includes("두 근을 구하시오") && text.includes("꼭짓점을 구하시오"), "the unapproved problems still print their question");
        await t.see("PDF 파일을 내려받았어요.");
      });
      await t.step("Markdown도 같은 규칙으로 받는다", async () => {
        await openExportMenu(t);
        const file = await t.download(() => t.click("Markdown 텍스트"));
        const text = readFileSync(file.path, "utf8");
        await t.expect(text.includes("## 2번 · 해설 없음") && text.includes("## 3번 · 해설 없음"), `2·3번 are 해설 없음 in Markdown: ${JSON.stringify(text.slice(0, 300))}`);
        await t.expect((text.match(/^### /gm) ?? []).length === 1, "only the approved problem's explanation is in the file");
      });
    },
  },
  {
    id: "UC-H02",
    title: "교사용·학생용 미리보기를 오가고, 승인 전에는 승인 전 미리보기라고 표시되며, PDF로 내보내기는 내보내기 규칙을 따른다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      await t.step("해설을 만들어 둔다(아직 승인 전)", () => drafted(t, SAMPLE.basic, { audience: "중3-1" }));
      await t.step("미리보기로 바꾼다", async () => {
        await t.click("미리보기", { roles: "input[type=radio]" });
        await waitPreview(t);
        await t.expect(await editionChecked(t, ".pdf-toolbar") === "교사용", "the teacher edition is the default");
        const text = await previewText(t, "preview-teacher.pdf");
        await t.expect(text.includes("교사용") && text.includes("승인 전 미리보기"), `the teacher PDF says 교사용 and 승인 전 미리보기: ${JSON.stringify(text.slice(0, 160))}`);
      });
      await t.step("학생용으로 바꾼다", async () => {
        const before = await previewSrc(t);
        await t.click("학생용", { roles: ".pdf-toolbar input[type=radio]" });
        await waitPreview(t, before);
        await t.expect(await editionChecked(t, ".pdf-toolbar") === "학생용", "학생용 is chosen");
        const text = await previewText(t, "preview-student.pdf");
        await t.expect(text.includes("학생용") && text.includes("승인 전 미리보기"), `the student PDF says 학생용 and 승인 전 미리보기: ${JSON.stringify(text.slice(0, 160))}`);
        await t.expect(!text.includes("교사용"), "the student PDF carries no teacher-only text");
      });
      // QA 2026-11-08: the button stayed enabled while every export was refused.
      await t.step("승인한 문항이 없으면 PDF로 내보내기가 꺼져 있고, 이유가 버튼 옆에 보인다", async () => {
        await t.see(NONE_APPROVED);
        const button = await previewExport(t);
        await t.expect(button.disabled, "PDF로 내보내기 is off with no approved problem");
        await t.expect(button.describedBy === "pdf-export-note", `the button names the reason (${button.describedBy})`);
      });
      await t.step("1번만 승인하고 저장하면 켜지고, 해설 없이 실릴 문항 수를 말한다", async () => {
        await t.click("편집", { roles: "input[type=radio]" });
        await t.waitFor(() => t.has("확인하고 이 문항 승인"), { message: "a draft to approve", timeout: 15_000 });
        await t.click("확인하고 이 문항 승인");
        await t.see("승인했어요");
        await save(t);
        await t.click("미리보기", { roles: "input[type=radio]" });
        await waitPreview(t);
        await t.see("아직 승인하지 않은 2문항은 해설 없이 문제만 실려요.");
        await t.expect(!(await previewExport(t)).disabled, "PDF로 내보내기 is on with one approved problem");
      });
      await t.step("미리보기에서 PDF로 내보내면 승인한 문항만 해설이 실린다", async () => {
        const file = await t.download(() => t.click("PDF로 내보내기"));
        await t.expect(file.head.subarray(0, 4).toString() === "%PDF", "a PDF arrives");
        const text = pdfText(file.path);
        await t.expect(!text.includes("승인 전 미리보기") && (text.match(/해설 없음/g) ?? []).length === 2, `the file prints 2·3번 as 해설 없음: ${JSON.stringify(text.slice(0, 300))}`);
        // On a phone the download toast sits over the bottom of the page, where the next step's button lands.
        if (await t.has("알림 닫기")) await t.click("알림 닫기");
      });
      await t.step("모두 승인하고 저장한다", async () => {
        await t.click("편집", { roles: "input[type=radio]" });
        await t.click("다음 검토할 문항");  // the approved 1번 is still the open problem
        await approveEverything(t);
        await save(t);
      });
      await t.step("승인 뒤 미리보기에는 승인 전 표시도, 해설 없음 안내도 없다", async () => {
        await t.click("미리보기", { roles: "input[type=radio]" });
        await waitPreview(t);
        await t.notSee("해설 없이 문제만");
        const text = await previewText(t, "preview-approved.pdf");
        await t.expect(!text.includes("승인 전 미리보기"), "an approved worksheet previews without the 승인 전 marker");
        await t.expect(text.includes(await editionChecked(t, ".pdf-toolbar")), "the PDF is the chosen edition");
      });
    },
  },
  {
    id: "UC-H03",
    title: "PDF·한글·Word·Markdown 파일을 받으면 형식이 맞고 이름에 해설지 제목이 들어간다",
    async run(t) {
      const title = "이차방정식 단원평가";
      await t.step("해설을 만들고 모두 승인해 저장한다", async () => {
        await drafted(t, SAMPLE.basic, { audience: "중3-1" });
        await approveEverything(t);
        await save(t);
      });
      await t.step("해설지 제목을 바꾼다", () => rename(t, title));
      await t.step("PDF를 받는다", async () => {
        await openExportMenu(t);
        await t.expect((await exportMenu(t)).items.every((item) => !item.disabled), "every format is open after approval");
        const file = await t.download(() => t.click("PDF 인쇄용"));
        await t.expect(file.head.subarray(0, 4).toString() === "%PDF", `PDF bytes (${hex(file.head)})`);
        await t.expect(file.name.endsWith(".pdf") && file.name.includes(title) && file.name.includes("교사용"), `file name names the worksheet and edition: ${file.name}`);
        const text = pdfText(file.path);
        await t.expect(text.includes(title) && text.includes("교사용"), "the PDF carries the title and the teacher edition");
        await t.see("PDF 파일을 내려받았어요.");
      });
      await t.step("한글(HWPX)을 받는다", async () => {
        await openExportMenu(t);
        const file = await t.download(() => t.click("한글(HWPX) 편집용"));
        await t.expect(hex(file.head).startsWith(PK), `HWPX is a ZIP container (${hex(file.head)})`);
        await t.expect(file.name.endsWith(".hwpx") && file.name.includes(title), `file name: ${file.name}`);
        const names = zipNames(file.path);
        await t.expect(names.includes("mimetype") && names.some((name) => /^Contents\/section\d+\.xml$/.test(name)), `HWPX parts: ${names.join(", ")}`);
        await t.see("한글 파일을 내려받았어요.");
      });
      await t.step("Word(DOCX)를 받는다", async () => {
        await openExportMenu(t);
        const file = await t.download(() => t.click("Word(DOCX) 편집용"));
        await t.expect(hex(file.head).startsWith(PK), `DOCX is a ZIP container (${hex(file.head)})`);
        await t.expect(file.name.endsWith(".docx") && file.name.includes(title), `file name: ${file.name}`);
        await t.expect(zipNames(file.path).includes("word/document.xml"), "DOCX has word/document.xml");
        await t.see("Word 파일을 내려받았어요.");
      });
      await t.step("Markdown을 받는다", async () => {
        await openExportMenu(t);
        const file = await t.download(() => t.click("Markdown 텍스트"));
        await t.expect(file.name.endsWith(".md") && file.name.includes(title), `file name: ${file.name}`);
        const text = readFileSync(file.path, "utf8");
        await t.expect(!text.includes("\u0000") && text.includes(title), "Markdown is text that starts from the title");
        await t.expect(text.includes("2x + 3 = 11") || text.includes("2x+3=11"), "Markdown carries the problems");
        await t.see("Markdown 파일을 내려받았어요.");
      });
      await t.step("학생용으로 바꿔 PDF를 받는다", async () => {
        await openExportMenu(t);
        await t.click("학생용", { roles: "[role=menu] input[type=radio]" });
        await t.expect(await editionChecked(t, "[role=menu]") === "학생용", "학생용 is chosen in the menu");
        const file = await t.download(() => t.click("PDF 인쇄용"));
        await t.expect(file.head.subarray(0, 4).toString() === "%PDF", "PDF bytes");
        await t.expect(file.name.includes(title) && file.name.includes("학생용"), `file name: ${file.name}`);
        const text = pdfText(file.path);
        await t.expect(text.includes("학생용") && !text.includes("교사용"), "the student PDF is the student edition");
      });
    },
  },
  {
    id: "UC-H04",
    title: "저장하지 않은 채 내보내려 하면 저장 안내를 받는다",
    async run(t) {
      let worksheetId = null;
      await t.step("해설을 만들고 승인만 하고 저장하지 않는다", async () => {
        await drafted(t, SAMPLE.basic, { audience: "중3-1" });
        await approveEverything(t);
        worksheetId = new URL(t.page.url()).searchParams.get("worksheet");
        await t.expect(worksheetId, "the address names the open worksheet");
        await t.expect((await t.saveState()).includes("저장하지 않은 변경"), `the header says the approvals are unsaved (${await t.saveState()})`);
      });
      await t.step("인쇄(Cmd+P)로 내보내려 하면 저장하라고 안내한다", async () => {
        await t.page.emulateMediaType("print");
        try {
          await t.see("변경 내용을 저장한 뒤 PDF로 내보내 주세요");
        } finally {
          await t.page.emulateMediaType(null);
        }
      });
      let toast = "";
      await t.step("저장하지 않은 채 내보내기 메뉴에서 PDF를 고른다", async () => {
        await openExportMenu(t);
        const file = await t.download(() => t.click("PDF 인쇄용"));
        toast = await toastText(t);
        await t.expect(file.head.subarray(0, 4).toString() === "%PDF", "a PDF arrives");
        const text = pdfText(file.path);
        await t.expect(!text.includes("승인 전"), "the file is the approved worksheet, not a stale saved copy");
        const saved = await t.api("GET", `/api/worksheets/${worksheetId}`);
        await t.expect(saved.json?.problems?.every((problem) => problem.solution?.status === "approved"), "the approvals were saved before the export");
        await t.expect((await t.saveState()).includes("저장됨"), `the header says 저장됨 (${await t.saveState()})`);
      });
      await t.step("저장했다는(또는 저장하라는) 안내가 보였다", async () => {
        const notices = await t.page.evaluate(() => [...document.querySelectorAll(".toast, .notice, [role=alert], .menu-note")].map((el) => el.textContent.trim()).join(" | "));
        await t.expect(/저장/.test(`${toast} ${notices}`), `exporting unsaved edits saved them silently; the teacher saw only ${JSON.stringify(toast || notices)}`);
      });
    },
  },
  {
    id: "UC-H05",
    title: "키보드만으로 내보내기 메뉴에서 형식과 판본을 고른다",
    async run(t) {
      await t.step("해설을 만들고 모두 승인해 저장한다", async () => {
        await drafted(t, SAMPLE.basic, { audience: "중3-1" });
        await approveEverything(t);
        await save(t);
      });
      await t.step("Tab으로 내보내기 버튼까지 간다", async () => {
        const edit = await t.find("편집", { roles: "input[type=radio]" });
        await edit.evaluate((el) => el.focus());
        for (let n = 0; n < 6; n += 1) {
          await t.press("Tab");
          const name = await t.page.evaluate(() => document.activeElement?.textContent.trim() ?? "");
          if (name === "내보내기") break;
        }
        await t.focusIs("내보내기");
      });
      await t.step("Enter로 열면 첫 형식에 초점이 간다", async () => {
        await t.press("Enter");
        await t.expect(await menuOpen(t), "Enter opens the menu");
        await t.focusIs("PDF 인쇄용");
      });
      await t.step("아래·위 화살표와 Home·End로 형식 사이를 움직인다", async () => {
        await t.press("ArrowDown");
        await t.focusIs("한글(HWPX) 편집용");
        await t.press("ArrowDown");
        await t.focusIs("Word(DOCX) 편집용");
        await t.press("ArrowDown");
        await t.focusIs("Markdown 텍스트");
        await t.press("Home");
        await t.focusIs("교사용");
        // Home/End on a radio stay with the radio group (controls.tsx), so the walk back down uses the arrows.
        await t.press("ArrowUp");
        await t.focusIs("Markdown 텍스트");
        await t.press("ArrowUp");
        await t.focusIs("Word(DOCX) 편집용");
        await t.press("End");
        await t.focusIs("Markdown 텍스트");
      });
      await t.step("툴바처럼 화살표로 학생용을 고르고, Space는 그 선택을 둔다", async () => {
        await t.press("Home");
        await t.focusIs("교사용");
        await t.press("ArrowDown");
        await t.focusIs("학생용");
        await t.expect(await editionChecked(t, "[role=menu]") === "학생용", "ArrowDown in the group chooses 학생용 (QA 2026-11-21)");
        await t.press("Space");
        await t.expect(await editionChecked(t, "[role=menu]") === "학생용", "Space keeps 학생용");
        await t.expect(await menuOpen(t), "choosing an edition keeps the menu open");
      });
      await t.step("왼쪽·오른쪽 화살표로 판본을 바꾼다", async () => {
        await t.press("ArrowLeft");
        await t.focusIs("교사용");
        await t.expect(await editionChecked(t, "[role=menu]") === "교사용", "ArrowLeft moves the choice to 교사용");
        await t.press("ArrowRight");
        await t.focusIs("학생용");
        await t.expect(await editionChecked(t, "[role=menu]") === "학생용", "ArrowRight moves the choice back to 학생용");
      });
      await t.step("Enter로 학생용 PDF를 받는다", async () => {
        await t.press("ArrowDown");
        await t.focusIs("PDF 인쇄용");
        const file = await t.download(() => t.press("Enter"));
        await t.expect(file.head.subarray(0, 4).toString() === "%PDF" && file.name.includes("학생용"), `a student PDF arrives (${file.name})`);
        await t.expect(!(await menuOpen(t)), "choosing a format closes the menu");
        await t.focusIs("내보내기");
      });
      await t.step("아래 화살표로 다시 열고 End, Space로 Markdown을 받는다", async () => {
        await t.press("ArrowDown");
        await t.expect(await menuOpen(t), "ArrowDown on the button opens the menu");
        await t.press("End");
        await t.focusIs("Markdown 텍스트");
        const file = await t.download(() => t.press("Space"));
        await t.expect(file.name.endsWith(".md"), `Markdown arrives (${file.name})`);
        await t.focusIs("내보내기");
      });
      await t.step("Esc로 닫으면 초점이 버튼으로 돌아온다", async () => {
        await t.press("Enter");
        await t.expect(await menuOpen(t), "the menu opens");
        await t.press("Escape");
        await t.expect(!(await menuOpen(t)), "Escape closes the menu");
        await t.focusIs("내보내기");
      });
      await t.step("Tab으로 메뉴 밖으로 나가면 메뉴가 닫힌다", async () => {
        await t.press("Enter");
        await t.press("Tab");
        await t.expect(!(await menuOpen(t)), "Tab out of the menu closes it");
        await t.focusNotLost();
      });
    },
  },
  {
    id: "UC-H06",
    title: "내보낸 한글(HWPX) 해설지를 새 문제지로 올리면 문항으로 읽힌다(QA 2026-11-24)",
    async run(t) {
      let file = null;
      let first = "";
      await t.step("해설을 만들고 모두 승인해 저장한다", async () => {
        await drafted(t, SAMPLE.basic, { audience: "중3-1" });
        await approveEverything(t);
        await save(t);
        first = worksheetId(t);
      });
      await t.step("교사용 한글(HWPX)을 받는다", async () => {
        await openExportMenu(t);
        file = await t.download(() => t.click("한글(HWPX) 편집용"));
        await t.expect(hex(file.head).startsWith(PK) && file.name.endsWith(".hwpx"), `an HWPX arrives (${file.name})`);
      });
      await t.step("새 해설지에 그 파일을 올리면 바로 문항이 생긴다", async () => {
        await t.click("새 해설지 만들기");
        await t.upload(file.path);
        await t.waitFor(() => worksheetId(t) && worksheetId(t) !== first, { message: "the new worksheet to open", timeout: 30_000 });
        await t.notSee("열지 못했어요");
        await t.notSee("한글 파일 읽기");
        const list = await problemList(t);
        await t.expect(list.map((item) => item.number.replace(/번$/, "")).join(",") === "1,2,3", `the three problems come back in order, got ${JSON.stringify(list)}`);
        await t.expect(list[0].text.replace(/\s+/g, "").includes("2x+3=11"), `problem 1 keeps its text: ${list[0].text}`);
      });
      await t.step("문항 글은 문제만 담고 해설은 따라오지 않는다", async () => {
        const worksheet = await savedWorksheet(t);
        await t.expect(worksheet.source.kind === "text" && worksheet.source.name === file.name, `the source is the HWPX read as text (${JSON.stringify(worksheet.source)})`);
        await t.expect(worksheet.problems.every((problem) => !problem.solution && !problem.confirmed), "new problems wait to be confirmed, with no explanation");
        await t.expect(worksheet.problems.every((problem) => !/답|단계/.test(problem.text.replace(/구하시오/g, ""))), `no explanation text came along: ${worksheet.problems.map((p) => p.text).join(" | ")}`);
      });
    },
  },
];
