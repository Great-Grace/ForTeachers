// K. 내 데이터 (docs/product/USE_CASES.md §3.K)
import { execFileSync } from "node:child_process";
import { save, SAMPLE, startWorksheet } from "../lib/flows.mjs";

async function openData(t) {
  await t.click("내 데이터");
  await t.see("내 데이터 내려받기", { timeout: 10_000 });
  await t.expect((await t.url()) === "/account", `the data page lives at /account (got ${await t.url()})`);
}

export default [
  {
    id: "UC-K03",
    title: "내 데이터를 ZIP 파일 하나로 받는다",
    async run(t) {
      let worksheetId = null;
      await t.step("문제지를 올려 저장한다", async () => {
        await startWorksheet(t, SAMPLE.basic, "k03-worksheet.txt");
        await save(t);
        worksheetId = new URL(t.page.url()).searchParams.get("worksheet");
        await t.expect(worksheetId, `the open worksheet is in the address (${await t.url()})`);
      });
      await t.step("내 데이터를 연다", () => openData(t));
      let file = null;
      await t.step("ZIP 파일 내려받기를 누르면 ZIP이 내려온다", async () => {
        file = await t.download(() => t.click("ZIP 파일 내려받기"));
        await t.expect(file.name.endsWith(".zip"), `the file is a .zip (got ${file.name})`);
        await t.expect(file.head.subarray(0, 4).equals(Buffer.from([0x50, 0x4b, 0x03, 0x04])), `the file starts with a ZIP header (got ${file.head.toString("hex")})`);
        await t.see("내 데이터 ZIP을 내려받았어요.");
      });
      await t.step("ZIP에 해설지, 올린 원문, 편집 기록이 들어 있다", async () => {
        const entries = execFileSync("unzip", ["-Z1", file.path], { encoding: "utf8" }).split("\n").filter(Boolean);
        for (const want of [`worksheets/${worksheetId}.json`, `worksheets/${worksheetId}/source.txt`, "feedback_events.json"]) {
          await t.expect(entries.includes(want), `${want} is in the ZIP (entries: ${JSON.stringify(entries)})`);
        }
        const source = execFileSync("unzip", ["-p", file.path, `worksheets/${worksheetId}/source.txt`], { encoding: "utf8" });
        await t.expect(source === SAMPLE.basic, "the uploaded worksheet comes back byte for byte");
        const sheet = JSON.parse(execFileSync("unzip", ["-p", file.path, `worksheets/${worksheetId}.json`], { encoding: "utf8" }));
        await t.expect(sheet.problems?.length === 3, `the worksheet holds its three problems (got ${sheet.problems?.length})`);
      });
    },
  },
];
