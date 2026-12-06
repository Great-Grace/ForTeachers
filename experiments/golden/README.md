# 골든셋 (Q2)

사용자가 직접 검수하는 해설 모음이다. 채점 기준: `docs/product/EXPLANATION_RUBRIC.md`.

- `selection.json`: 30건(문항 30개, 양식별 10건, 중1~고3).
- `v1/`: 2026-10-15 생성 결과(`run.py` 출력과 `grade.py` 채점). 정답 29, 오답 0, 미출력 1(cyl-H: 지름이 주어진 원기둥을 카탈로그 유형으로 분류해 `needs_review`로 거부됨).
- `build_review.py`: 오프라인 검수 화면 `review/index.html`을 만든다(`--run <폴더>`로 다른 실행, `--json`으로 옛 `golden.json`도). 네트워크 없이 열리고 KaTeX를 품는다(한 장에 수 MB라 `*/index.html`은 저장소에 넣지 않고 필요할 때 만든다). 30건 각각 R1~R7(1~4점)·종합 판단 A~D·메모를 매기면 브라우저에 자동 저장되고, "내보내기"로 완료한 문항만 `reviews-<날짜>.jsonl`(줄마다 `{"key":"<case>@<frame>","R1":..,"R7":..,"verdict":"A","note":""}`)로 받는다.
- `load_reviews.py`: 내보낸 파일을 읽고 검사한다(키가 selection에 있는지, 점수 1~4 정수, 판단 A~D). 틀린 줄은 줄 번호와 함께 `ValueError`. 테스트 `test_load_reviews.py`는 `scripts/verify.sh` 7단계에서 돈다.
