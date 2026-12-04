/** A built-in worksheet for trying the app without a file at hand (UC-A06, UC-M01). The problems are written for
 * ForTeachers, not taken from any textbook; each one exercises a different part of the flow: a linear equation, a
 * quadratic, a function graph (the explanation draws it) and a probability. All sit at or below 중3-1. Every problem
 * is of a kind the live pipeline answered in the public measurement (docs/reports/QUALITY_GATE_RUNS.md); a system of
 * equations is left out because that kind (mid-E1) came back without an explanation, and a demo should not open on a
 * failure. */
export const SAMPLE_WORKSHEET = {
  title: "예제 문제지",
  fileName: "예제 문제지.txt",
  text: [
    "1. 일차방정식 $3x - 7 = 2x + 5$의 해를 구하시오.",
    "",
    "2. 이차방정식 $x^2 - 5x + 6 = 0$의 두 근의 합을 구하시오.",
    "",
    "3. 이차함수 $y = x^2 - 4x + 3$의 그래프의 꼭짓점의 좌표를 구하시오.",
    "",
    "4. 서로 다른 두 개의 주사위를 동시에 던질 때, 나온 눈의 수의 합이 4일 확률을 구하시오.",
    "",
  ].join("\n"),
} as const;

export function sampleFile(): File {
  return new File([SAMPLE_WORKSHEET.text], SAMPLE_WORKSHEET.fileName, { type: "text/plain" });
}
