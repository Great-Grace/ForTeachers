# 품질 게이트 판정 (2026-11-01, todo 14)

호스팅 서비스 시절(2026-11)의 배포 전 품질 게이트 기록이다. 기계 판정은 `experiments/live_eval/gate.py`, 근거 실측은 `QUALITY_GATE_RUNS.md`·`FIGURE_THEME_EVAL.md`와 비공개 세트 검수(배포하지 않음).

## gate.py 출력

입력: run A 공개 95(실서비스 경로) · 고난도 24(CLI) · 비공개 수능형 40(CLI)의 결과와 채점, run A 판정기 결과, 최신 검증 로그(`6ef9a24`).

```
(a) wrong answers: PASS 0 (graded 159 rows + 0 verdicts embedded in results across 3 result files; no_output 9)
(b) verify receipt: PASS 1 (last line "ALL CHECKS PASSED")
(c) explanation quality: FAIL 0 (quality bar was never measured: no --calibration and no --grades were given)
(d) HWPX user check: GAP 0 (no user Hancom result)
VERDICT: FAIL (2 PASS, 1 FAIL, 1 GAP)
```

스캔(합성 20·실제 15)·그림 22·기하 재측정 100·도형 문항 실측은 run.py 형식이 아니라 gate.py에 넣지 않았다. 각 보고서 기준 오답은 모두 0이다.

## 사용자 결정

- **(c) 해설 품질: 사용자 직접 판단으로 갈음(2026-11-01).** 판정기는 교사 채점과 보정되지 않았고 run A 표본 20문항 채점도 하지 않았다. 사용자는 골든 v2·기하 검수·도형 문항 검수 페이지를 그림과 함께 직접 보고 "해설이 마음에 든다, 다음 단계로"라고 결정했다. 참고 수치(미보정 판정기, run A 83건): A 9 · B 67 · C 7 · D 0. 기하 직접 검수(수정 후 96건): A 68 · B 25 · C 3 · D 0.
- **(d) 한컴 확인: 미확인(GAP)으로 두고 이후 확인.** 기계 검사(6/6 열기·수식 객체·2단·글꼴)는 통과했다.
- **U4(접힌 단계 표시)**: 기본값 유지 — ADR-006 표시(번호 없는 수식)를 그대로 쓴다.

## 판정

**통과(사용자 결정 포함).** 기계 기준 (a)(b) 통과, (c)는 사용자 판단으로 갈음, (d)는 미확인으로 기록. 배포 단계(todo 15부터)를 시작한다.

## 알려진 남은 과제(게이트를 막지 않음)

- 도형 문항 단계별 그림: 등비급수 8문항 최종 라운드와 기하 100문항 재측정 미완(구독 CLI 호출 정지).
- 본문 선분 이름 띄어쓰기(`A C`), 수식만 있는 단계, 그림 직각 표시 오독(T02형).
- 검증기가 답에서만 성립하는 식을 반려(맞는 풀이 3건 미출력), 판독기가 선지를 본문에 붙임, 표 영역을 이미지로 분류.
