// B. 문제지 올리기 (docs/product/USE_CASES.md §3.B)
import { unlinkSync } from "node:fs";
import { crc32, deflateSync } from "node:zlib";
import { openProblem, problemList, progress, worksheetId } from "../lib/screen.mjs";

// ---- files a teacher might pick ----------------------------------------------------------------------------------

/** A one-page PDF with a real text layer (Helvetica, ASCII), so the upload reads it like a printed worksheet. */
function textPdf(lines) {
  return pagesPdf([lines]);
}

/** A ZIP archive with the files stored uncompressed: enough for a Word document. */
function storedZip(files) {
  const locals = [], centrals = [];
  let offset = 0;
  for (const [name, text] of Object.entries(files)) {
    const title = Buffer.from(name, "utf8"), data = Buffer.from(text, "utf8"), sum = crc32(data);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0); local.writeUInt16LE(20, 4); local.writeUInt16LE(0x0800, 6);
    local.writeUInt32LE(sum, 14); local.writeUInt32LE(data.length, 18); local.writeUInt32LE(data.length, 22);
    local.writeUInt16LE(title.length, 26);
    const central = Buffer.alloc(46);
    central.writeUInt32LE(0x02014b50, 0); central.writeUInt16LE(20, 4); central.writeUInt16LE(20, 6);
    central.writeUInt16LE(0x0800, 8); central.writeUInt32LE(sum, 16); central.writeUInt32LE(data.length, 20);
    central.writeUInt32LE(data.length, 24); central.writeUInt16LE(title.length, 28); central.writeUInt32LE(offset, 42);
    locals.push(local, title, data);
    centrals.push(central, title);
    offset += 30 + title.length + data.length;
  }
  const directory = Buffer.concat(centrals), end = Buffer.alloc(22), count = Object.keys(files).length;
  end.writeUInt32LE(0x06054b50, 0); end.writeUInt16LE(count, 8); end.writeUInt16LE(count, 10);
  end.writeUInt32LE(directory.length, 12); end.writeUInt32LE(offset, 16);
  return Buffer.concat([...locals, directory, end]);
}

/** A Word worksheet with one paragraph per line (the server converts it with LibreOffice). */
function wordDocx(lines) {
  const escape = (text) => text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const body = lines.map((line) => `<w:p><w:r><w:t xml:space="preserve">${escape(line)}</w:t></w:r></w:p>`).join("");
  return storedZip({
    "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
    "_rels/.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
    "word/document.xml": `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>${body}</w:body></w:document>`,
  });
}

/** A PDF whose pages each carry the given text lines; a page with no lines has only a drawn box and no text layer,
 * standing in for a scanned page inside a printed PDF. */
function pagesPdf(pages) {
  const escape = (line) => line.replace(/[\\()]/g, (c) => `\\${c}`);
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    `<< /Type /Pages /Kids [${pages.map((_, at) => `${4 + at * 2} 0 R`).join(" ")}] /Count ${pages.length} >>`,
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
  ];
  for (const [at, lines] of pages.entries()) {
    const body = lines.length
      ? ["BT", "/F1 12 Tf", "16 TL", "72 760 Td", ...lines.map((line) => `(${escape(line)}) '`), "ET"].join("\n")
      : "2 w 72 520 468 200 re S 120 600 m 480 660 l S";
    objects.push(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents ${5 + at * 2} 0 R >>`);
    objects.push(`<< /Length ${Buffer.byteLength(body)} >>\nstream\n${body}\nendstream`);
  }
  let out = "%PDF-1.4\n";
  const offsets = [];
  objects.forEach((object, at) => { offsets.push(Buffer.byteLength(out)); out += `${at + 1} 0 obj\n${object}\nendobj\n`; });
  const xref = Buffer.byteLength(out);
  out += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n${offsets.map((at) => `${String(at).padStart(10, "0")} 00000 n \n`).join("")}`;
  out += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return Buffer.from(out, "latin1");
}

/** A one-page PDF laid out like an HWP export: ordinary text in one Helvetica, the equations in a second Helvetica
 * whose ToUnicode map sends digits and the fraction bar to the Private Use Area (U+E034-U+E03D, U+E06D), as HWP's
 * equation font does. The text layer is real Unicode yet does not carry the math, so the server reads the page from
 * its image. */
function hwpMathPdf() {
  const cmap = ["/CIDInit /ProcSet findresource begin", "12 dict begin", "begincmap", "/CMapName /HwpEq def",
    "1 begincodespacerange", "<00> <FF>", "endcodespacerange", "1 beginbfrange", "<31> <39> <E034>", "endbfrange",
    "2 beginbfchar", "<30> <E03D>", "<2F> <E06D>", "endbfchar", "endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"].join("\n");
  const body = ["BT /F1 11 Tf 72 760 Td (1. Compute ) Tj /F2 11 Tf (3/4 x 2/5) Tj /F1 11 Tf ( and simplify.) Tj ET",
    "BT /F1 11 Tf 72 742 Td ((1) 1  (2) 2  (3) 3  (4) 4  (5) 5) Tj ET",
    "BT /F1 11 Tf 72 724 Td (2. Solve ) Tj /F2 11 Tf (2x + 3 = 11) Tj /F1 11 Tf ( for x.) Tj ET"].join("\n");
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [6 0 R] /Count 1 >>",
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /ToUnicode 5 0 R >>",
    `<< /Length ${cmap.length} >>\nstream\n${cmap}\nendstream`,
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents 7 0 R >>",
    `<< /Length ${body.length} >>\nstream\n${body}\nendstream`,
  ];
  let out = "%PDF-1.4\n";
  const offsets = [];
  objects.forEach((object, at) => { offsets.push(Buffer.byteLength(out)); out += `${at + 1} 0 obj\n${object}\nendobj\n`; });
  const xref = Buffer.byteLength(out);
  out += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n${offsets.map((at) => `${String(at).padStart(10, "0")} 00000 n \n`).join("")}`;
  out += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return Buffer.from(out, "latin1");
}

/** A white PNG page, standing in for a phone photo of a worksheet (the offline server "reads" fixed problems). */
export function scanPng(width = 600, height = 800) {
  const chunk = (type, data) => {
    const length = Buffer.alloc(4);
    length.writeUInt32BE(data.length);
    const typed = Buffer.concat([Buffer.from(type, "latin1"), data]);
    const crc = Buffer.alloc(4);
    crc.writeUInt32BE(crc32(typed) >>> 0);
    return Buffer.concat([length, typed, crc]);
  };
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width, 0);
  header.writeUInt32BE(height, 4);
  header[8] = 8;  // bit depth
  header[9] = 2;  // RGB
  const row = Buffer.alloc(1 + width * 3, 255);
  row[0] = 0;
  const pixels = deflateSync(Buffer.concat(Array.from({ length: height }, () => row)));
  return Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), chunk("IHDR", header), chunk("IDAT", pixels), chunk("IEND", Buffer.alloc(0))]);
}

// ---- what the screen shows ---------------------------------------------------------------------------------------

/** Saved worksheets in the 내 해설지 list (read from the page, so it works with the phone drawer closed too). */
const savedTitles = (t) => t.page.evaluate(() => [...document.querySelectorAll(".saved-work .saved-item strong")].map((el) => el.textContent.trim()));

/** Picks a file through the replace-source dialog's 파일 바꾸기, the way the browser's file picker would. */
async function replaceWith(t, path) {
  const [chooser] = await Promise.all([t.page.waitForFileChooser({ timeout: 5000 }), t.click("파일 바꾸기")]);
  await chooser.accept([path]);
  await t.settle(400, 30_000);
}

const BASIC = "2학기 중간 대비\n\n1. 방정식 2x + 3 = 11의 해를 구하시오.\n\n2. 이차방정식 x^2 - 5x + 6 = 0의 두 근을 구하시오.\n\n3. 연립방정식 x + y = 5, x - y = 1을 푸시오.\n\n4. 부등식 3x - 2 > 7을 푸시오.\n";
const BASIC_TEXTS = ["방정식 2x + 3 = 11의 해를 구하시오.", "이차방정식 x^2 - 5x + 6 = 0의 두 근을 구하시오.", "연립방정식 x + y = 5, x - y = 1을 푸시오.", "부등식 3x - 2 > 7을 푸시오."];

export default [
  {
    id: "UC-B01",
    title: "텍스트 문제지를 올리면 번호대로 문항이 나뉘고, 첫 화면이 문항 확인이다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      await t.step("앱을 연다", () => t.openApp());
      await t.step("텍스트 문제지를 올린다", async () => {
        await t.uploadText("b01-문제지.txt", BASIC);
        const list = await problemList(t);
        await t.expect(list.length === 4, `4 problems on screen, got ${list.length}: ${JSON.stringify(list)}`);
        await t.expect(JSON.stringify(list.map((item) => item.number)) === JSON.stringify(["1번", "2번", "3번", "4번"]), `numbers in order, got ${JSON.stringify(list.map((item) => item.number))}`);
        for (const [at, text] of BASIC_TEXTS.entries()) await t.expect(list[at].text === text, `problem ${at + 1} reads ${JSON.stringify(text)}, got ${JSON.stringify(list[at].text)}`);
        await t.notSee("2학기 중간 대비");  // the page title above problem 1 is not a problem
      });
      await t.step("첫 화면이 문항 확인 단계다", async () => {
        const current = await t.page.evaluate(() => document.querySelector(".stage-nav [aria-current=step]")?.textContent ?? "");
        await t.expect(current.includes("문항 확인"), `stage nav marks 문항 확인 as current, got ${JSON.stringify(current)}`);
        await t.expect(await t.page.evaluate(() => [...document.querySelectorAll(".page-title h2")].some((h) => h.textContent.trim() === "문항 확인")), "page heading is 문항 확인");
        await t.expect(await progress(t) === "0 / 4 확인", `progress reads 0 / 4 확인, got ${JSON.stringify(await progress(t))}`);
        await t.see("b01-문제지.txt");
        const id = worksheetId(t);
        await t.expect(id, "the address names the new worksheet (?worksheet=)");
        const saved = await t.api("GET", `/api/worksheets/${id}`);
        await t.expect(saved.json?.problems?.length === 4, `server holds 4 problems, got ${saved.json?.problems?.length}`);
      });
    },
  },
  {
    id: "UC-B02",
    title: "글자 PDF도 쪽 이미지를 읽어 문항을 만들고, 읽은 문항은 원문에서 자기 부분(문항 부분 보기)이 보인다",
    async run(t) {
      await t.step("앱을 연다", () => t.openApp());
      await t.step("글자 PDF를 올리면 쪽 이미지를 읽으라고 하고, 글자층의 번호만 자리로 둔다", async () => {
        await t.upload(t.file("b02-test.pdf", textPdf(["Unit 3 review", "", "1. Solve 2x + 3 = 11.", "", "2. Find the roots of x^2 - 5x + 6 = 0.", "", "3. Solve 3x - 2 > 7."])));
        await t.see("문항 확인", { timeout: 15_000 });
        await t.see("쪽 이미지를 읽어 문항으로 나눠요", { timeout: 15_000 });
        await t.see("정답·해설 쪽은 문항으로 넣지 않아요");
        await t.notSee("수식이 글자로 저장되지 않아");
        await t.expect(await t.has("쪽 이미지 읽기"), "a 쪽 이미지 읽기 button");
        const list = await problemList(t);
        await t.expect(JSON.stringify(list.map((item) => item.number)) === JSON.stringify(["1번", "2번", "3번"]) && list.every((item) => !item.text.includes("Solve")),
          `a placeholder per printed number and no text from the layer, got ${JSON.stringify(list)}`);
        await t.see("b02-test.pdf");
        await t.see("1쪽");
      });
      await t.step("쪽 이미지 읽기를 누르면 문항이 생긴다", async () => {
        await t.click("쪽 이미지 읽기");
        await t.waitFor(async () => /문제지 \d+쪽을 읽었어요|문제지 쪽을 읽지 못했어요/.test(await t.text()), { timeout: 30_000, message: "the read to end" });
        await t.see("문제지 1쪽을 읽었어요");
        const list = await problemList(t);
        await t.expect(list.length >= 2 && list.every((item) => item.text), `the read made problems with text, got ${JSON.stringify(list)}`);
      });
      await t.step("2번 문항을 열면 원문의 그 문항 부분이 보인다", async () => {
        await openProblem(t, 2);
        await t.see("문제지 원본");
        const crop = await t.page.evaluate(() => {
          const img = document.querySelector(".source-pane .source-crop img");
          return img ? { alt: img.getAttribute("alt"), loaded: img.complete && img.naturalWidth > 0 } : null;
        });
        await t.expect(crop, "the source pane shows the problem's band of the page (.source-crop)");
        await t.expect(crop.loaded, "the page image loaded");
        await t.expect(/1페이지 원문/.test(crop.alt ?? ""), `the page image says what it is, alt=${JSON.stringify(crop.alt)}`);
        await t.expect(await t.has("쪽 전체 보기"), "a way to see the whole page");
      });
      await t.step("쪽 전체 보기와 문항 부분만 보기를 오간다", async () => {
        await t.click("쪽 전체 보기");
        await t.expect(await t.page.evaluate(() => !document.querySelector(".source-pane .source-crop") && Boolean(document.querySelector(".source-pane img.source-image"))), "the whole page replaces the band");
        await t.click("이 문항 부분만 보기");
        await t.expect(await t.page.evaluate(() => Boolean(document.querySelector(".source-pane .source-crop img"))), "back to the problem's band");
      });
    },
  },
  {
    id: "UC-B03",
    title: "스캔 이미지, 스캔 쪽이 섞인 PDF, 수식이 글자로 저장되지 않은 PDF를 올리면 그 쪽을 읽을 수 있고, 문항과 그림 조건 확인 칸이 나오며, 읽은 문항은 원문에서 자기 띠만 보인다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      await t.step("앱을 연다", () => t.openApp());
      await t.step("스캔 이미지를 올린다", async () => {
        await t.upload(t.file("b03-scan.png", scanPng()));
        await t.see("스캔한 쪽을 읽어 문항으로 나눠요", { timeout: 15_000 });
        await t.expect(await t.has("스캔한 쪽 읽기"), "a 스캔한 쪽 읽기 button");
        await t.see("b03-scan.png");
      });
      await t.step("스캔한 쪽 읽기를 누르면 진행이 보이고 문항이 생긴다", async () => {
        // The read takes about half a second offline: watch the page for the progress card instead of racing it.
        await t.page.evaluate(() => {
          window.__sawProgress = null;
          const look = () => {
            const bar = document.querySelector(".job-card [role=progressbar]");
            if (bar && !window.__sawProgress) window.__sawProgress = document.querySelector(".job-card")?.textContent.replace(/\s+/g, " ").trim();
          };
          new MutationObserver(look).observe(document.body, { subtree: true, childList: true, characterData: true });
        });
        await t.click("스캔한 쪽 읽기");
        await t.waitFor(async () => /문제지 \d+쪽을 읽었어요|문제지 쪽을 읽지 못했어요/.test(await t.text()), { timeout: 30_000, message: "transcription to end" });
        const saw = await t.page.evaluate(() => window.__sawProgress);
        await t.expect(saw && /문제지 쪽을 읽고 있어요/.test(saw) && /\d+ \/ \d+쪽/.test(saw), `a progress card with N / M쪽 showed while reading, saw ${JSON.stringify(saw)}`);
        await t.see("문제지 1쪽을 읽었어요");
        const list = await problemList(t);
        await t.expect(list.length >= 2 && list.every((item) => item.text), `the read made problems with text, got ${JSON.stringify(list)}`);
      });
      await t.step("그림이 필요한 문항에 그림 조건 확인 칸이 있다", async () => {
        const figureNumber = await t.page.evaluate(() => [...document.querySelectorAll(".problem-grid .problem-tile")]
          .find((tile) => tile.textContent.includes("그림 확인 필요"))?.querySelector(".problem-number")?.textContent.replace("번", "").trim() ?? null);
        await t.expect(figureNumber, "a problem is marked 그림 확인 필요");
        await openProblem(t, figureNumber);
        await t.see("그림 조건");
        await t.expect(await t.has("그림 조건 1", { roles: "input" }), "the read figure facts are editable fields");
        const check = await t.find("그림과 비교했고, 조건이 맞아요", { roles: "input[type=checkbox]" });
        await t.expect(!(await check.evaluate((el) => el.disabled || el.checked)), "the figure check is offered, not pre-ticked");
        await t.expect(await t.has("그림 없이 풀 수 있어요", { roles: "input[type=checkbox]" }), "the 그림 없이 풀 수 있어요 choice");
      });
      await t.step("그림 조건을 확인한다", async () => {
        await t.click("그림과 비교했고, 조건이 맞아요", { roles: "input[type=checkbox]" });
        await t.see("그림 확인됨");
      });
      await t.step("글자 쪽 뒤에 스캔 쪽이 붙은 PDF로 바꾸면 두 쪽 모두 읽으라고 한다", async () => {
        await t.click("다른 파일로 바꾸기");
        await replaceWith(t, t.file("b03-mixed.pdf", pagesPdf([["1. Solve 2x + 3 = 11.", "", "2. Find the roots of x^2 - 5x + 6 = 0."], []])));
        await t.see("b03-mixed.pdf", { timeout: 15_000 });
        await t.see("2쪽을 읽어야 문항이 생기고", { timeout: 15_000 });
        const list = await problemList(t);
        await t.expect(list.length === 3 && list.every((item) => !item.text.includes("Solve")),
          `page 1's two printed numbers and one placeholder for page 2, none with layer text, got ${JSON.stringify(list)}`);
      });
      await t.step("쪽 이미지 읽기를 누르면 두 쪽을 읽어 모든 문항에 글이 생긴다", async () => {
        await t.click("쪽 이미지 읽기");
        await t.waitFor(async () => /문제지 \d+쪽을 읽었어요|문제지 쪽을 읽지 못했어요/.test(await t.text()), { timeout: 30_000, message: "both pages to be read" });
        await t.see("문제지 2쪽을 읽었어요");
        const list = await problemList(t);
        await t.expect(list.length >= 4 && list.every((item) => item.text), `every problem has text after the read, got ${JSON.stringify(list)}`);
        await t.notSee("2쪽을 읽어야 문항이 생기고");
      });
      await t.step("수식이 글자로 저장되지 않은 글자 PDF로 바꾸면 왜 이미지를 읽는지 말한다", async () => {
        await t.click("다른 파일로 바꾸기");
        await replaceWith(t, t.file("b03-hwp-math.pdf", hwpMathPdf()));
        await t.see("b03-hwp-math.pdf", { timeout: 15_000 });
        await t.see("수식이 글자로 저장되지 않아", { timeout: 15_000 });
        await t.see("몇 분 걸릴 수 있어요");
        await t.notSee("스캔한 쪽");
        await t.expect(await t.has("쪽 이미지 읽기"), "a 쪽 이미지 읽기 button");
        const list = await problemList(t);
        // The text layer still shows the page's problem numbers: one placeholder per number, none with the broken text.
        await t.expect(list.length === 2 && list.every((item) => !/Compute|3\/4/.test(item.text)),
          `a placeholder per printed number, no broken text, got ${JSON.stringify(list)}`);
      });
      await t.step("쪽 이미지 읽기를 누르면 문항이 생긴다", async () => {
        await t.click("쪽 이미지 읽기");
        await t.waitFor(async () => /문제지 \d+쪽을 읽었어요|문제지 쪽을 읽지 못했어요/.test(await t.text()), { timeout: 30_000, message: "the read to end" });
        await t.see("문제지 1쪽을 읽었어요");
        const list = await problemList(t);
        await t.expect(list.length >= 2 && list.every((item) => item.text), `the read made problems with text, got ${JSON.stringify(list)}`);
        await t.notSee("수식이 글자로 저장되지 않아");
      });
      await t.step("읽은 문항을 열면 원문에서 그 문항의 띠만 보인다", async () => {
        // The text layer kept the problem numbers: each problem read from the image takes the band its number heads.
        await openProblem(t, 1);
        await t.see("문제지 원본");
        const crop = await t.page.evaluate(() => {
          const img = document.querySelector(".source-pane .source-crop img");
          return img ? { alt: img.getAttribute("alt"), loaded: img.complete && img.naturalWidth > 0 } : null;
        });
        await t.expect(crop, "the source pane shows the read problem's band of the page (.source-crop), not the whole page");
        await t.expect(crop.loaded, "the page image loaded");
        await t.expect(/1페이지 원문/.test(crop.alt ?? ""), `the band is of page 1, alt=${JSON.stringify(crop.alt)}`);
        await t.expect(await t.has("쪽 전체 보기"), "a way to see the whole page");
        const id = worksheetId(t);
        const saved = await t.api("GET", `/api/worksheets/${id}`);
        const bands = Object.fromEntries((saved.json?.problems ?? []).map((item) => [item.number, item.crop]));
        await t.expect(Array.isArray(bands["1"]) && Array.isArray(bands["2"]) && bands["1"][3] <= bands["2"][1],
          `problems 1 and 2 hold their own bands, 1 above 2, got ${JSON.stringify(bands)}`);
        await t.expect(bands["3"] === null || bands["3"] === undefined, `a number the layer does not show gets no band, got ${JSON.stringify(bands["3"])}`);
      });
    },
  },
  {
    id: "UC-B04",
    title: "지원하지 않는 파일을 고르면 올릴 수 있는 형식을 한국어로 알려 주고, 해설지는 그대로다",
    async run(t) {
      const sheet = () => t.file("b04-수행평가.xlsx", Buffer.concat([Buffer.from("PK\u0003\u0004", "latin1"), Buffer.alloc(2048, 1)]));
      let listAfterFirstPick = null;
      await t.step("앱을 연다", () => t.openApp());
      await t.step("빈 작업공간에서 엑셀 파일을 고른다", async () => {
        await t.upload(sheet());
        await t.see("지원하지 않는 파일이에요");
        await t.see(/PDF.{0,3}한글.{0,12}Word.{0,20}TXT/);
        listAfterFirstPick = (await t.api("GET", "/api/worksheets")).json?.worksheets?.map((item) => `${item.title} (${item.problemCount}문항)`) ?? null;
      }, { allowHttp: [415] });
      await t.step("텍스트 문제지를 올린다", () => t.uploadText("b04-문제지.txt", BASIC));
      await t.step("다른 파일로 바꾸기에서 엑셀 파일을 고른다", async () => {
        const before = await problemList(t);
        await t.click("다른 파일로 바꾸기");
        await t.see("문제지를 바꿀까요?");
        await replaceWith(t, sheet());
        await t.see("지원하지 않는 파일이에요");
        await t.see(/PDF.{0,3}한글.{0,12}Word.{0,20}TXT/);
        const after = await problemList(t);
        await t.expect(JSON.stringify(after) === JSON.stringify(before), `problems unchanged after the refused file: before ${JSON.stringify(before)} after ${JSON.stringify(after)}`);
        await t.see("b04-문제지.txt");
        await t.expect(!(await t.saveState()).includes("저장하지 않은"), "nothing left unsaved");
      }, { allowHttp: [415] });
      await t.step("실패한 첫 파일이 빈 해설지를 남기지 않았다", async () => {
        await t.expect(Array.isArray(listAfterFirstPick) && listAfterFirstPick.length === 0,
          `the refused first file should leave 내 해설지 empty, but it holds ${JSON.stringify(listAfterFirstPick)}`);
      });
    },
  },
  {
    id: "UC-B05",
    title: "빈 파일이나 문항이 없는 파일이면 직접 입력으로 이어 갈 길이 보인다",
    async run(t) {
      await t.step("앱을 연다", () => t.openApp());
      await t.step("빈 파일을 고른다", async () => {
        await t.upload(t.file("b05-빈파일.txt", ""));
        await t.see("빈 파일이에요");
        const manual = await t.find("문제를 직접 입력할게요");
        await t.expect(!(await manual.evaluate((el) => el.disabled)), "문제를 직접 입력할게요 is offered and enabled");
        await t.expect(await t.has("파일 선택"), "파일 선택 is still offered");
      });
      await t.step("문항 번호가 없는(공백뿐인) 파일을 고른다", async () => {
        await t.upload(t.file("b05-공백.txt", "\n   \n\t\n"));
        await t.see("문항 확인", { timeout: 15_000 });
        await t.see("내용을 채우거나 문항을 삭제해 주세요");
      });
      await t.step("빈 문항을 열어 직접 입력한다", async () => {
        await openProblem(t, 1);
        await t.see("문항 내용이 비어 있어요");
        await t.fill("문제", "방정식 2x + 3 = 11의 해를 구하시오.", { roles: "textarea" });
        await t.expect(!(await (await t.find("확인 완료")).evaluate((el) => el.disabled)), "확인 완료 becomes available once the problem has text");
        await t.notSee("문항 내용이 비어 있어요");
      });
    },
  },
  {
    id: "UC-B06",
    title: "너무 큰 파일을 고르면 크기 한도를 말해 준다",
    async run(t) {
      await t.step("앱을 연다", () => t.openApp());
      await t.step("21MB PDF를 고른다", async () => {
        const path = t.file("b06-큰파일.pdf", Buffer.concat([Buffer.from("%PDF-1.4\n", "latin1"), Buffer.alloc(21 * 1024 * 1024, 32)]));
        try {
          await t.upload(path);
          await t.see("20MB");
          await t.see(/20MB 이하/);
        } finally {
          unlinkSync(path);
        }
        const list = (await t.api("GET", "/api/worksheets")).json?.worksheets ?? [];
        await t.expect(list.length === 0, `no worksheet is made for a file that cannot be sent, got ${JSON.stringify(list.map((item) => item.title))}`);
        await t.expect(await t.has("파일 선택"), "the teacher can pick another file");
      });
    },
  },
  {
    id: "UC-B07",
    title: "파일 없이 직접 입력으로 시작하면 빈 문항 하나가 열리고, 입력하면 저장할 수 있다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      let fieldAfterOneChoice = null;
      await t.step("앱을 연다", () => t.openApp());
      await t.step("문제를 직접 입력할게요를 누른다", async () => {
        await t.click("문제를 직접 입력할게요");
        await t.see("문항 확인");
        fieldAfterOneChoice = await t.has("문제", { roles: "textarea" });
        // Keep going the way a teacher would, so the rest of the journey is still checked.
        if (!fieldAfterOneChoice && await t.has("문제를 직접 입력할게요")) await t.click("문제를 직접 입력할게요");
        await t.find("문제", { roles: "textarea" });
        const list = await problemList(t);
        await t.expect(list.length === 1 && list[0].number === "1번", `one empty problem 1번, got ${JSON.stringify(list)}`);
      });
      await t.step("문제를 입력한다", async () => {
        await t.fill("문제", "부등식 3x - 2 > 7을 푸시오.", { roles: "textarea" });
        await t.expect((await t.saveState()).includes("저장하지 않은 변경"), `save state says unsaved, got ${JSON.stringify(await t.saveState())}`);
      });
      await t.step("저장한다", async () => {
        await t.click("저장");
        await t.waitFor(async () => (await t.saveState()) === "저장됨", { message: "저장됨" });
        const saved = await t.api("GET", `/api/worksheets/${worksheetId(t)}`);
        await t.expect(saved.json?.problems?.[0]?.text === "부등식 3x - 2 > 7을 푸시오.", `server holds the typed problem, got ${JSON.stringify(saved.json?.problems)}`);
      });
      await t.step("한 번의 선택으로 빈 문항이 열렸다", async () => {
        await t.expect(fieldAfterOneChoice, "문제를 직접 입력할게요 on the empty workspace should open one empty problem; it opened an empty worksheet with a second upload well and the same button");
      });
    },
  },
  {
    id: "UC-B08",
    title: "다른 파일로 바꾸기 전에 확인을 묻고, 바꾸면 새 파일의 문항이 들어온다",
    async run(t) {
      await t.step("문제지를 올린다", async () => {
        await t.openApp();
        await t.uploadText("b08-처음.txt", BASIC);
      });
      await t.step("다른 파일로 바꾸기를 누르면 확인을 묻는다", async () => {
        await t.click("다른 파일로 바꾸기");
        await t.see("문제지를 바꿀까요?");
        await t.see("새 파일의 내용으로 바뀌어요");
      });
      await t.step("닫기를 누르면 아무것도 바뀌지 않는다", async () => {
        await t.click("닫기");
        await t.notSee("문제지를 바꿀까요?");
        await t.focusIs("다른 파일로 바꾸기");
        await t.expect((await problemList(t)).length === 4, "still 4 problems");
        await t.see("b08-처음.txt");
      });
      await t.step("파일 바꾸기로 새 파일을 고른다", async () => {
        await t.click("다른 파일로 바꾸기");
        await replaceWith(t, t.file("b08-새파일.txt", "1. 일차함수 y = 2x + 1의 기울기를 구하시오.\n\n2. 원의 넓이가 9π일 때 반지름을 구하시오.\n"));
        await t.see("b08-새파일.txt", { timeout: 15_000 });
        const list = await problemList(t);
        await t.expect(JSON.stringify(list.map((item) => item.number)) === JSON.stringify(["1번", "2번"]), `the new file's 2 problems, got ${JSON.stringify(list)}`);
        await t.expect(list[0].text === "일차함수 y = 2x + 1의 기울기를 구하시오.", `new problem 1, got ${JSON.stringify(list[0]?.text)}`);
        await t.notSee("b08-처음.txt");
        await t.notSee("연립방정식");
        await t.expect(await progress(t) === "0 / 2 확인", `progress restarts at 0 / 2 확인, got ${JSON.stringify(await progress(t))}`);
      });
    },
  },
  {
    id: "UC-B09",
    title: "한글·Word 문제지를 올리면 PDF로 바꾼 쪽을 보여 주고, 그 파일을 읽으면 문항이 생긴다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      await t.step("앱을 연다", () => t.openApp());
      await t.step("Word 문제지를 올리면 쪽을 보여 주고 Word 파일을 읽으라고 한다", async () => {
        await t.upload(t.file("b09-1학기 중간 대비.docx", wordDocx([
          "1학기 중간 대비", "1. 이차방정식 x^2 - 5x + 6 = 0의 두 근의 합을 구하시오.", "2. 함수 f(x) = x^2 - 4x + 1의 최솟값을 구하시오.",
        ])));
        await t.see("Word 파일을 읽어 문항으로 나눠요", { timeout: 60_000 });
        await t.expect(await t.has("Word 파일 읽기"), "a Word 파일 읽기 button");
        await t.see("b09-1학기 중간 대비.docx");
        await t.notSee("스캔한 쪽 읽기");
      });
      await t.step("Word 파일 읽기를 누르면 쪽을 읽고 문항이 생긴다", async () => {
        await t.click("Word 파일 읽기");
        await t.waitFor(async () => /문제지 \d+쪽을 읽었어요|문제지 쪽을 읽지 못했어요/.test(await t.text()), { timeout: 30_000, message: "the read to end" });
        await t.see("문제지 1쪽을 읽었어요");
        const list = await problemList(t);
        await t.expect(list.length >= 2 && list.every((item) => item.text), `the read made problems with text, got ${JSON.stringify(list)}`);
        await t.notSee("Word 파일을 읽어 문항으로 나눠요");
      });
    },
  },
];
