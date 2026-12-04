// A. 시작 (docs/product/USE_CASES.md §3.A)

export default [
  {
    id: "UC-A06",
    title: "처음 연 빈 작업공간에서 다음 할 일을 찾는다",
    screens: ["desktop-light", "phone-light", "phone-dark"],
    async run(t) {
      await t.step("처음 연 빈 작업공간", async () => {
        await t.openApp();
        await t.see("첫 해설지를 만들어 볼까요?");
        await t.expect(await t.has("파일 선택"), "파일 선택 is offered");
        await t.expect(await t.has("문제를 직접 입력할게요"), "직접 입력 is offered");
        await t.expect(await t.has("예제 문제지로 해 볼게요"), "a sample worksheet is offered for trying without a file");
        await t.notSee(/로그인|회원가입|로그아웃/);
        const inView = await t.page.evaluate(() => [...document.querySelectorAll(".getting-started .start-option button")]
          .every((button) => button.getBoundingClientRect().bottom <= window.innerHeight));
        await t.expect(inView, "every start option is visible without scrolling");
      });
    },
  },
];
