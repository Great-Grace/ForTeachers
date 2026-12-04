# live_eval: 실제 생성 회귀 평가

실행 중인 로컬 서버를 통해 문항을 하나씩 실제로 생성하고, 저장된 원시 정답을 sympy 정답과 비교한다.
**실제 모델을 쓴다.** 기본(`agent`) 모드면 실행하는 사람의 구독 한도를, API 키 모드면 그 키의 요금을 쓴다. 실행 전에
범위를 정하고, API 키 모드면 월 상한(`FORTEACHERS_API_MONTHLY_MICRO_USD`)을 정한다.

## 파일
- `cases.json`: 95건. 기존 46건(중학~고1 카탈로그 유형, 경계 6건 포함)과 중1~고3 전 과목 49건(과목 7 × 난이도 3 × 2, 증명 3, 경계 4).
  케이스마다 해설 대상 `audience`(교사가 고를 반: 2022 교육과정에서 그 단원이 배치된 학기·과목, 단원보다 높은 개념이 꼭 필요하면 그 학년),
  근거 `audience_basis`, 확신도 `audience_confidence`(high/medium/low)가 있다. 서버는 대상 없이는 생성하지 않으므로(ADR-006 개정)
  `run.py`·`dev_run.py`는 기본으로 이 값을 쓴다(`--audience case`). low/medium은 사용자 검토 대상이다.
- `build_cases.py`: 중1~고3 49건의 정답을 sympy로 계산하는 원본(`generated_k12.json` 출력). 정답 문자열은 개방형 문법을 따른다.
- `run.py`: 케이스마다 워크시트를 만들고 생성을 실행한다. 이어 하기 가능. 2건씩 병렬.
- `grade.py`: 서버 데이터의 `runs.sqlite3`에서 원시 정답을 읽어 채점한다.

## 실행
```bash
# 1) 서버를 별도 데이터 폴더로 띄운다(Docker 없이)
FORTEACHERS_PORT=8011 FORTEACHERS_DATA_PATH=<data> server/.venv/bin/python -m server
# 2) 다른 터미널에서 작업자를 그 서버에 붙인다(API 키 모드면 필요 없다)
FORTEACHERS_URL=http://127.0.0.1:8011 FORTEACHERS_DATA_PATH=<data> python3 agent/worker.py run
# 3) 실행
server/.venv/bin/python experiments/live_eval/run.py --out <out.jsonl>
# 4) 채점
OUT=<out.jsonl> DATA=<data> server/.venv/bin/python experiments/live_eval/grade.py
```

## 개발용 모델로 실행 (API 키 없이, `dev_run.py`)
서버 없이 엔진을 직접 불러, 구독 CLI(`claude -p`)로 같은 단계와 검증기를 돌린다. 요청 모드는 `dev`이고 예산 장부를 쓰지 않는다. 개발·모델 비교용이다.
```bash
server/.venv/bin/python experiments/live_eval/dev_run.py --provider claude --data <dir> --out <out.jsonl> [--model sonnet] [--jobs 3] [ids...]
```
- 결과 줄의 `state`는 `record_fixtures.py`와 같은 뜻(검증된 초안이면 `completed`), `pipeline_state`는 실제 상태(`needs_review` 포함), `verdict`는 검증 여부와 무관한 정답 채점이다.
- `--data`는 `record_fixtures.py`가 읽는 구조라 개발 실행도 재생 데이터로 만들 수 있다.

## 판정
- `correct` / `WRONG`: 원시 정답이 sympy 정답과 같은지(해집합·순서쌍·값 비교). **WRONG은 0이어야 한다.**
- `no_output`: 해설을 내지 못함. `OK_refused` / `BAD_answered`: 거부해야 할 문항의 처리.
- `proof_done`: 증명은 자동 채점하지 않는다. 해설을 사람이 읽는다.
- 인프라 실패(네트워크, 구독 한도, 에이전트 없음)는 품질 실패와 섞지 말고 따로 다시 돌린다.

## 품질 게이트 (`gate.py`)
측정 파일만으로 PASS/FAIL을 정한다. 기준별 한 줄과 종료 코드(0 = PASS/GAP만, 1 = FAIL 있음, 2 = 입력 거부)를 낸다.
```bash
server/.venv/bin/python experiments/live_eval/gate.py \
  --results run-a-standard.jsonl run-b-standard.jsonl run-c-standard.jsonl run-d-standard.jsonl \
  --grade graded-a-standard.json graded-b-standard.json ...   # OUT 파일마다 하나, 반복 가능
  --quality-run run-a-standard.jsonl                          # (c)를 재는 실행 (기본: 첫 --results)
  --judge judged.jsonl [--calibration calibration.json] \
  [--grades reviews.jsonl [--sample sample.txt]] \
  --verify-log verify.log [--hwpx-check report.md] [--out gate.json]
```
- (a) 모든 결과 파일과 `--grade` 행에서 오답 0. `grade.py`는 OUT 한 줄당 한 행을 쓰고 frame을 남기지 않으므로,
  케이스별로 결과 행 수만큼 grade 행이 있어야 한다(같은 id가 여러 양식에 있으면 행 수로 센다).
  한 결과 파일이 같은 id를 여러 양식에 넣으면 grade 행에 `frame`이 없을 때 exit 2. 같은 `--results`/
  `--grade` 경로를 두 번 주면 exit 2. `seconds: 0` 재생 행은 FAIL.
- (b) `verify.sh` 로그 마지막 줄 `ALL CHECKS PASSED` (뒤에 `EXIT=0` 한 줄은 허용).
- (c) 이름 붙인 실행 하나에서만 재고, 출력 줄에 그 실행 파일 이름을 적는다. judge가 보정됐으면 D=0, C<=5%;
  아니면 사용자가 채점한 20개 이상 표본(`--grades`의 키 또는 `--sample`)에서 D=0, C<=10%.
  그 실행의 `completed` 유닛은 모두 분모에 들어간다 — `judge.py`가 증명·MANUAL 해설까지 채점하므로
  proof_done·MANUAL의 judge D도 (c)를 실패시킨다. 다른 실행 파일의 행만 무시한다.
- (d) Hancom 점검표가 6개 파일(3양식 x 2판)을 모두 덮고 모든 항목이 명시적 통과 표시(x/X/v/V/✓/o/O)여야
  PASS. 일부만 덮거나 `[아니오] 통과` 같은 표시는 FAIL, 보고서가 없으면 GAP(계획의 기록된 결정).

## 양식별 블록 구조
`run.py --frame lesson --out lesson.jsonl`처럼 양식마다 결과 파일을 따로 만든다. `python check_blocks.py standard.jsonl lesson.jsonl mistakes.jsonl`이 필수 블록, 순서, 실수 개수·유형(계산 실수 최대 1개)을 검사한다. 정답 채점은 `grade.py`로 따로 한다.

## 기준 결과 (2026-10-15, 1회 측정)
95건: 정답 82, 증명 3, 정상 거부 7, 비수학 응답 1, 해설 실패 2, **오답 0**. 결함 3건 수정 후 재실행 7건 모두 해결.
상세: `docs/reports/OPEN_CURRICULUM_EVAL.md`.

## 회귀 테스트 기록 및 재생 (Record & Replay)

실제 생성 실행 결과를 저장된 모델 출력(artifacts) 기반의 결정론적 오프라인 회귀 테스트로 변환하여 API 비용 없이 파이프라인(검증기, CAS 검산, 대상 학년 검사, 설명 검증, 조립)을 검증합니다.

### 1. 픽스처 기록 (Record)
```bash
python experiments/live_eval/record_fixtures.py \
  --data <data_dir_1> --results <results_file_1> \
  --data <data_dir_2> --results <results_file_2> \
  --cases experiments/live_eval/cases.json \
  --out experiments/live_eval/fixtures/replay_public.jsonl
```
또는 `--append` 옵션으로 여러 실행 결과를 하나의 픽스처 파일에 덧붙일 수 있습니다.

### 2. 회귀 테스트 실행 (Replay)
```bash
# 공개 픽스처 재생
python -m unittest experiments/solution_space/test_replay_regression.py

# 저장소에 없는 자기 픽스처도 함께 재생할 경우
FORTEACHERS_PRIVATE_REPLAY=<path/to/replay.jsonl> \
python -m unittest experiments/solution_space/test_replay_regression.py
```


## 녹화본 재실행 벤치 (`rerun_recorded.py`)

실제 실행에서 남긴 서버 데이터 폴더(`runs.sqlite3`, `app.sqlite3`, `harness/rejected/`)를 그대로 읽어, 모델 호출 없이 지금 코드의 검증·해설 검사·화면 조립을 다시 돌리고 숫자가 나빠지면 실패한다. 위의 Record & Replay는 고른 문항을 픽스처로 옮겨 파이프라인 전체를 재생하고, 이 벤치는 시험지 전체 녹화본을 옮기지 않고 그 자리에서 센다.

```bash
PY=server/.venv/bin/python
# 기준 만들기(코드를 바꾸기 전)
$PY experiments/live_eval/rerun_recorded.py --data <data-dir> [--data <dir2>] --baseline <폴더>/baseline.json --write-baseline
# 코드를 바꾼 뒤: 게이트가 나빠지면 exit 1과 함께 어느 게이트인지 출력
$PY experiments/live_eval/rerun_recorded.py --data <data-dir> [--data <dir2>] --baseline <폴더>/baseline.json
```

- 네 가지를 다시 계산한다: (1) 녹화된 풀이 경로를 `OpenStages._open_explore`로 다시 채점, (2) 녹화된 해설 출력을 오늘의 밀도·계획으로 `validate_document`, (3) `LiveHarness._solution`으로 화면을 조립해 `quality_lint`로 집계, (4) 거부됐던 explore·narrate 출력이 지금은 통과하는지(`rejected_*_pass_now`, 줄어들면 게이트: 거부 출력을 살리던 수정이 되돌아간 것이다).
- 게이트 목록과 허용 폭은 스크립트 docstring에 있다. 기준과 녹화본의 실행 수가 다르면 비교하지 않고 exit 2.
- 출력은 개수, 8자로 자른 실행 id, 수식·따옴표·숫자·비ASCII 문자를 지운 검사 문구뿐이다. 녹화본에는 올린 문제지의 글이 들어 있으므로 기준 파일과 메모(`<기준 폴더>/memo`)는 저장소 밖(또는 git에서 제외된 폴더)에만 둔다.
- 기본값 `--cas inprocess`는 워커 프로세스 안에서 같은 `open_checks._run`을 같은 제한 시간으로 돌린다(494건 약 2분). `--cas subprocess`는 운영과 같은 `bounded`를 쓴다(느림). 메모는 실행 입력과 엔진·서버 소스 전체의 해시가 같을 때만 재사용된다.
- 래퍼: `bash scripts/bench.sh`가 위 실행을 대신한다. 기준 파일은 `FT_BENCH_BASELINE`(기본값은 `scripts/bench.sh` 참고, git에서 제외된 위치), 워커 수는 `FT_BENCH_WORKERS`(기본 8)이고 나머지 인자는 `rerun_recorded.py`로 그대로 넘긴다.
- 데이터 폴더 이름은 기준 파일의 최상위 `data` 키에서 읽는다(저장소에 경로를 적지 않는다). 기준 파일이나 그 폴더 중 하나라도 없으면 `bench: skipped (no private QA data)`를 출력하고 exit 0 — 녹화본이 없는 클론에서도 실패하지 않는다. 녹화본은 배포하지 않으므로 받은 그대로의 클론에서는 항상 건너뛴다.
- 종료 코드는 벤치 그대로다: 0 = 기준보다 나쁜 게이트 없음, 1 = 게이트가 나빠짐(어느 게이트인지 출력), 2 = 기준과 실행 수가 달라 비교하지 않음.
- 한계: 방법 수준 검사(모델 호출)와 경로 선택은 다시 하지 않고 녹화된 선택을 쓴다. 오늘의 계획이 녹화 당시와 다르면(접던 단계를 이제 한 문장으로 쓰게 한 경우 등) 그 해설은 `narration_regressions`에 잡히므로, 계획을 일부러 바꾼 뒤에는 기준을 다시 쓴다. `narration_regressions_recorded_plan`은 녹화 당시 계획으로 본 순수한 검사기 회귀다.

## 해설만 다시 쓰기 (`renarrate.py`)

해설 문장을 고칠 때마다 한 회분을 전부 다시 돌리면 탐색 결과가 흔들려 문장 효과만 볼 수 없다. 이 도구는 녹화본의 **검증된 풀이를 그대로 두고** narrate 단계만 오늘 코드로 다시 부른다. 경로는 재구현이 아니라 운영 그대로다: 기록의 facts와 `Explored`를 `HarnessPipeline`의 재개 경로(`_solved_key`/`_keep_solved`/`_take_solved`)에 넣어 `generate`를 돌리므로, 계획·밀도·지시문·`validate_document`·재요청이 서버와 같은 코드로 돈다. 조립은 `LiveHarness._checks`/`._solution`, 렌더는 `quality_lint.render`다.

```bash
PY=server/.venv/bin/python
# 1) $0 재생: 기록된 해설을 오늘 검사로 통과시켜 지면을 다시 만든다 (자기 확인 포함)
$PY experiments/live_eval/renarrate.py --data <녹화본 데이터 폴더> --title "<해설지 제목>" \
    --problems "<문항 목록>" --replay --out <저장소 밖 폴더>
# 2) 유료 A/B: 같은 풀이 위에서 오늘 지시문으로 다시 쓴다 (상한 필수, 키는 환경 변수에서만)
$PY experiments/live_eval/renarrate.py --data <녹화본 데이터 폴더> --title "<해설지 제목>" \
    --problems "<문항 목록>" --live --cap-usd 0.8 --out <저장소 밖 폴더>
```

- `--data`는 읽기 전용으로 연다. 실행 기록은 `--out` 아래 새 폴더(`data/`, `data-2/`, …)에 만든다: 같은 요청 키로 `runs.sqlite3`가 옛 결과를 0초에 돌려주는 함정을 피한다.
- 출력: `render.txt`(고른 문항을 세트 순서로, `quality_lint --render`와 같은 렌더), `solutions.json`(조립된 지면), `summary.json`(문항별 상태·narrate 호출 수·재요청·거부 사유·비용), 재생이면 `comparison.json`(저장된 지면과의 차이: 문항·줄 수만).
- `--problems "공통 3,확통 28"`처럼 문항을 고른다. `--set judged`는 관리자의 비공개 녹화본에 맞춘 고정 세트라, 다른 녹화본에는 `--problems`를 쓴다.
- `--live`는 `--cap-usd` 없이는 시작하지 않는다. 상한은 `--out` 아래 새 `budget.sqlite3`의 `BudgetLedger`로 강제되고, 상한을 넘길 예약이 나오면 그 호출 전에 멈추며 이후 문항은 `skipped:budget_blocked`가 된다. 끝에 정산·미정산 금액과 문항별 비용을 출력한다.
- 그림은 기본으로 기록된 장면을 다시 쓴다(모델 호출 없음, 오늘 `check_scene`을 그대로 통과). `--illustrate`(live 전용)일 때만 다시 그린다.
- 자기 확인: 재생 모드에서 `render.txt`를 `quality_lint --render`와 문항별로 비교해 `same N/M, differs: …`를 출력한다. 오늘 계획이 기록된 해설을 거부하면(예: 오늘 계획의 주의 단계가 다름) 그 문항은 `refused_today`와 마스킹된 사유로 나오고 렌더에서 빠진다 — 그것도 결과다.
- live 실행이 몇십 초 만에 끝나면 모델을 부르지 않은 것이다: `summary.json`의 정산 금액·토큰을 먼저 본다(재생 실패는 예약을 해제하고 실패로 남는다).
- 한계: 풀이·검증은 다시 하지 않는다(`selected_changed`가 나오면 오늘 `select_path`가 다른 경로를 골랐다는 뜻). 재생은 기록에 담긴 해설 한 건만 답하므로, 오늘 검사가 거부하면 재요청을 흉내 내지 않고 거기서 멈춘다.

