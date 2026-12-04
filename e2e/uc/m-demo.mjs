// M. 심사·체험 (docs/product/USE_CASES.md §3.M)
import { approveAll, chooseFrame, confirmAll, generate, save } from "../lib/flows.mjs";

export default [
  {
    id: "UC-M01",
    title: "파일 없이 예제 문제지로 처음부터 끝까지 체험한다",
    screens: ["desktop-light", "phone-light"],
    async run(t) {
      await t.openApp();
      await t.step("예제 문제지로 시작", async () => {
        await t.click("예제 문제지로 해 볼게요");
        await t.see("남은 4문항 모두 확인", { timeout: 15_000 });
        await t.see("예제 문제지");
        await t.see("주사위");
      });
      await t.step("문항 확인", () => confirmAll(t));
      await t.step("대상·양식", () => chooseFrame(t, { audience: "중3-1" }));
      await t.step("해설 만들기", () => generate(t));
      await t.step("승인·저장", async () => {
        await approveAll(t);
        await save(t);
      });
      await t.step("미리보기", async () => {
        await t.click("미리보기", { roles: "button, [role=tab], [role=radio], input[type=radio]" });
        await t.see(/미리보기|PDF/);
      });
    },
  },
  {
    id: "UC-M02",
    title: "새 해설지 만들기의 시작 화면에서도 예제 문제지를 고를 수 있다",
    screens: ["desktop-light"],
    async run(t) {
      await t.openApp();
      await t.click("예제 문제지로 해 볼게요");
      await t.see("문항 확인", { timeout: 15_000 });
      await t.step("새 해설지에서 예제 문제지", async () => {
        await t.click("새 해설지 만들기");
        await t.see("문제지를 올려 주세요");
        await t.click("예제 문제지로 해 볼게요");
        await t.see("남은 4문항 모두 확인", { timeout: 15_000 });
      });
    },
  },
];
