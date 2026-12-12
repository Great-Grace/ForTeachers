# ForTeachers 구조

선생님 컴퓨터에서 도는 1인용 프로그램이다. 서버는 컨테이너 안에서 대시보드·검산·문서 도구를 맡고, 모델 작업은
컨테이너 밖에서 선생님의 AI 에이전트가 맡는다. 이렇게 정한 이유는 [ADR-015](adr/015-local-agent-driven.md)에 있다.

## 1. 구성 요소

| 구성 요소 | 위치 | 하는 일 |
|---|---|---|
| 실행 스크립트 | `ft` | `docker compose`로 서버를 켜고, 대시보드를 열고, 작업자를 실행한다 |
| 컨테이너 | `Dockerfile`, `compose.yaml` | 대시보드 번들(`dist`), 서버, 문서 도구(pandoc 3.9.0.2, Typst, LibreOffice + H2Orestart, 글꼴). `127.0.0.1:8030`에만 포트를 연다. 데이터는 `./data`를 `/data`로 마운트한다 |
| 대시보드 | `src/` | React 18 + Vite. 문항 확인, 양식·대상, 해설 편집·승인, 내보내기. 에이전트 연결 상태 표시(`src/AgentStatus.tsx`) |
| 서버 | `server/` | Python 3.12 이상, 표준 라이브러리 `http.server` + SQLite. 경로표 `routes.py`, 작업 `jobs.py`, 생성 연결 `harness.py`, 내보내기(`pdf_export.py`, `docx_export.py`, `hwpx_export.py`) |
| 생성 엔진 | `engine/` | 단계 실행(`pipeline.py`, `stage_execution.py`), CAS 검산(`open_checks.py`, `open_verification.py`), 단계별 모델 배치(`routing.py`). 서버가 그대로 가져다 쓴다 |
| 에이전트 대기열 | `engine/agent_provider.py` | `AgentProvider`(엔진이 부르는 공급자)와 `AgentBroker`(메모리 안 요청 대기열) |
| 작업자 | `agent/worker.py` | 호스트에서 도는 표준 라이브러리 Python. 요청을 받아 `claude -p`나 `codex exec`로 답하거나(`run`), 에이전트가 손으로 답하도록 파일로 내려놓는다(`next`, `answer`) |
| 해설지 명령 | `agent/desk.py` | `./ft list`·`new`·`open`·`save`·`read`·`make`·`job`·`page`·`export`·`versions`·`restore`·`delete`. 대시보드가 하는 일을 같은 API로 셸에서 한다 |
| 연결 진단 | `agent/reach.py` | `./ft`가 서버나 Docker에 닿지 못한 원인(꺼짐, 에이전트 샌드박스, 프록시, 토큰, 파일 권한)을 한 줄로, 다음 할 일을 `다음:` 줄로 쓴다. `./ft doctor`의 본체다 |
| 터미널 출력 | `agent/term.py` | 터미널일 때만 색·✓/✗ 표시·표를 붙이고(`NO_COLOR`, `FORCE_COLOR`), 파이프로 나가는 글(에이전트가 읽는 글)은 그대로 둔다. 인자 오류를 한국어로 쓰는 `Parser` |
| 스킬 | `skills/forteachers/SKILL.md`, `AGENTS.md` | 셸을 쓰는 에이전트가 직접 답할 때 따르는 지침 |

계정은 없다. 모든 요청은 한 명의 로컬 선생님(`server/app.py`의 `LOCAL_USER`)으로 처리한다. 표의 `owner` 열은
남아 있고 값은 항상 `local`이다.

모델 작업을 누가 하느냐는 `FORTEACHERS_PROVIDER`(`server/config.py`)가 정한다. 기본 `agent`는 아래의 대기열을
쓰고, `anthropic`·`openai`는 선생님의 API 키로 직접 호출하며 엔진의 가격 장부(`ledger.BudgetLedger`,
`data/budget.sqlite3`)가 `FORTEACHERS_API_MONTHLY_MICRO_USD` 아래로 막는다.

## 2. 문항 하나가 초안이 되기까지

"해설 만들기"를 눌렀을 때(기본 `agent` 모드):

1. 대시보드가 `POST /api/worksheets/{id}/generate`를 보낸다. `server/routes.py`의 `generate`가
   `Jobs.start`(`server/jobs.py`)로 작업을 만들고 바로 작업 정보를 돌려준다. 진행은 `GET /api/jobs/{id}/events`로
   흘러간다.
2. 작업 스레드(`Jobs._run` → `_solve_pass` → `_solve`)가 문항을 `FORTEACHERS_PROBLEM_WORKERS`개씩 동시에
   처리한다. 같은 문항·같은 설정의 검증된 해설이 있으면 다시 쓰고(`_generate_or_reuse`,
   `server/generation_cache.py`), 없으면 `LiveHarness.generate`(`server/harness.py`)를 부른다.
3. `LiveHarness.generate`가 엔진의 `HarnessPipeline.generate`(`pipeline.py`)를 부른다. 엔진은 단계를 차례로
   돈다: extract → crosscheck(독립 풀이, explore와 동시에 요청) → explore → verify(모델 없이 sympy) → narrate,
   필요하면 illustrate.
4. 모델이 필요한 단계마다 `StageExecution._invoke`(`stage_execution.py`)가 `provider.invoke(spec)`를 부른다.
   `AgentProvider.invoke`는 `AgentBroker.ask`로 요청표(`_Ticket`)를 대기열에 넣고 `AgentBroker.wait`에서 그
   스레드를 멈춰 둔다.
5. 작업자나 에이전트가 `GET /api/agent/next`로 가장 오래된 요청을 가져가고(`AgentBroker.claim`), 답을
   `POST /api/agent/requests/{id}/answer`로 보낸다(`AgentBroker.answer`). 기다리던 스레드가 깨어난다.
6. `AgentProvider.invoke`가 답을 단계의 출력으로 풀고(`contracts.decode_wire`), `StageExecution`이 스키마
   (`_validate_output`)와 단계별 검사(CAS 검산, 독립 풀이와 답 대조, 해설 문장 검사)를 돌린다. 반려되면
   `_quality_call`이 검사기의 이유를 `repair_feedback`으로, 반려된 답을 `previous_output`으로 입력에 넣어 같은 단계를
   한 번 더 요청한다. 이 재요청도 대기열의 새 요청이다. 반려된 출력은 `data/harness/rejected/` 아래에 남는다.
7. 엔진이 검증된 풀이를 돌려주면 `LiveHarness`가 화면용 해설(`Solution`)로 조립하고, `Jobs._persist`가 그
   사이 선생님이 문항을 고치지 않았을 때만 해설지에 저장한다.
8. 문항이 초안 없이 끝나면 이유가 종류별로 남는다(`server/reasons.py`). 에이전트가 없거나(`agent_missing`)
   구독 한도에 닿으면(`agent_quota`) 작업 전체가 그 이유로 끝난다(`jobs.FATAL`, `reasons.agent_stop`).

쪽 읽기(`POST /api/worksheets/{id}/transcribe`)와 블록 AI 수정(`.../revise-block`)도 같은 대기열을 거친다.
쪽 읽기는 쪽마다 먼저 `locate` 단계(`engine/page_figures.py`)로 그림·표의 상자, 속한 문항 번호, 배치(옆/아래)를
받고, 그 상자에 빨간 테두리와 `그림n`·`표n`을 그린 쪽으로 `transcribe`를 요청한다. 상자는 쪽 이미지별로
재사용된다(`generation_cache.regions_key`). 텍스트 PDF의 그림 찾기(`.../figures`)도 같은 `locate`를 쓰고, 그림은
읽은 문항 번호가 한 번뿐인 문항에, 아니면 번호 영역이 감싸는 문항에 붙는다(`jobs._attach_figures`). 2026-12-07
전에는 컨테이너 안의 레이아웃 모델(PP-DocLayoutV2)이 이 일을 했다([비교](reports/FIGURE_BOXES_EVAL.md)).

`agent` 모드의 실행은 엔진의 `dev` 모드다(`AgentProvider.is_dev`): 단계와 검사는 같고 가격 장부만 쓰지 않는다.

## 3. 에이전트 프로토콜

### 경로

| 경로 | 인증 | 내용 |
|---|---|---|
| `GET /api/agent/status` | 대시보드(출처 검사) | `{provider, connected, workers:[{name, backend, busy}], waiting, answering}` |
| `GET /api/agent/next?wait=초&worker=이름&backend=이름` | 토큰 | 다음 요청(JSON) 또는 없으면 204. `wait`은 서버가 20초로 자르므로 작업자는 다시 물어야 한다 |
| `GET /api/agent/requests/{id}/image` | 토큰 | 요청에 딸린 쪽·그림 이미지(없으면 404) |
| `POST /api/agent/requests/{id}/answer?worker=이름` | 토큰 | 답 제출. 받으면 200 `{"verdict": "accepted"\|"rejected"\|"pending", "reason"}`(검사 결과를 `FORTEACHERS_AGENT_VERDICT_WAIT`초까지 기다림, `?verdict_wait=`로 줄일 수 있음), 요청이 이미 끝났거나 다른 작업자로 넘어갔으면 409 `request_gone` |

작업자 이름은 `worker` 쿼리(또는 `X-Agent-Worker` 헤더)로 주고, 받은 이름과 보내는 이름이 같아야 답이 받아들여진다.

### 요청 (`_Ticket.view`)

| 필드 | 내용 |
|---|---|
| `id` | 요청 id |
| `stage` | `extract`, `crosscheck`, `explore`, `narrate`, `illustrate`, `locate`, `transcribe`, `classify`, `revise` |
| `request_key` | 엔진의 요청 키(기록용) |
| `instructions` | 이 단계의 지시문 |
| `input` | 입력 JSON 텍스트. 반려 뒤의 재요청이면 안에 `repair_feedback`과 반려된 답 `previous_output`이 있다 |
| `schema` | 답이 지켜야 할 JSON 스키마 |
| `image` | 이미지의 MIME 종류(`image/png`·`jpeg`·`webp`·`gif`) 또는 `null`. 내용은 image 경로에서 받는다 |
| `hint` | `{model, effort, max_output_tokens}`: 실측으로 정한 배치(`routing.py`)가 썼을 모델·노력. 작업자가 가진 모델에 맞춘다 |

### 답

- 성공: `{"output": {…스키마에 맞는 객체…}, "model": "이름", "usage": {…}}`. `model`과 `usage`는 선택이고 기록에만
  쓴다.
- 실패: `{"error": "코드", "message": "…"}`. 코드는 `quota`, `network`, `timeout`, `incomplete`, `unsupported`,
  `output_limit`(`agent_provider.WORKER_ERRORS`). 그 밖의 값은 `incomplete`로 기록한다.
- `output`이 스키마대로 풀리지 않으면 엔진에는 `invalid_output` 실패로 전달된다.

### 시간 제한 (`AgentBroker`)

| 값 | 기본 | 뜻 |
|---|---|---|
| `wait_for_agent` | 600초 (`FORTEACHERS_AGENT_WAIT`) | 아무도 가져가지 않은 요청이 기다리는 시간. 넘으면 `agent_missing` |
| `lease` | 900초 | 가져간 요청의 답을 기다리는 시간. 넘으면 한 번 대기열로 돌아가고(대기 시간도 새로 센다), 두 번째에도 넘으면 `timeout` |
| `seen_for` | 45초 | 마지막으로 본 뒤 이 시간 동안은 작업자를 연결된 것으로 센다(대기 중이거나 요청을 쥔 작업자는 항상 연결됨) |

대기열은 메모리에만 있다. 서버가 꺼지면 기다리던 요청은 `network` 실패로 끝나고(`AgentBroker.close`), 작업은
저장한 데까지 남는다.

### 작업자 (`agent/worker.py`)

- `run`: 스레드 `--parallel`개(기본 2)가 각각 20초 길게 묻기를 반복한다. 요청마다 백엔드의
  `answer(request, image)`를 한 번 부르고 결과를 보낸다. `quota` 실패 뒤에는 5분 쉰다. 요청 하나의 제한 시간은
  `--timeout`(기본 600초)이다.
- `Claude`: `claude -p`를 도구·설정·MCP·세션 저장 없이 빈 임시 폴더에서 실행하고 `--json-schema`로 구조화 출력을
  받는다. 힌트의 모델 이름에서 haiku·sonnet·opus를 고르고(없으면 sonnet), 노력 수준을 그대로 넘긴다.
- `Codex`: `codex exec`를 읽기 전용 샌드박스·빈 임시 폴더에서 실행하고 `--output-schema`로 마지막 메시지를 받는다.
  노력 힌트만 쓰고(xhigh·max는 high로) 모델은 `--model`이 없으면 Codex 기본값이다.
- `Replay`: `experiments/live_eval/fixtures/replay_public.jsonl`의 녹화된 답으로 답한다. 모델 없이 흐름을 확인할
  때 쓴다(`--backend replay`).
- 사용량 기록: `run`과 `answer`는 답한 요청마다 단계, 요청 키, 수리 여부, 걸린 시간, 답한 모델, 입력 글자 수, 토큰 수를 `.forteachers/usage.jsonl`에 한 줄씩 남긴다(`--log 파일`로 바꾸고 `--log off`로 끈다). 문항 글과 답은 적지 않는다. 토큰 수는 `claude -p` 결과에서만 알 수 있고, 스킬 방식과 Codex는 호출 수·시간만 남는다. `./ft report`가 이를 단계별·문항별로 더한다(요청 키 끝의 `:단계[:open]:initial|repair…`를 떼면 문항 키다). "API가" 열은 같은 토큰을 API 정가(`worker.PRICES`, 엔진 `ledger.PRICES`와 같은 값)로 셈한 것으로, 구독 한도에서 모델끼리의 무게를 가늠하는 기준일 뿐 청구액이 아니다.
- `next` / `answer`: 요청을 `.forteachers/requests/<id>/`에 `instructions.md`, `input.json`, `schema.json`, 이미지로
  내려놓고, 에이전트가 쓴 `answer.json`을 보낸다. 사용법은 `skills/forteachers/SKILL.md`.

## 4. 신뢰 경계

- **네트워크.** `compose.yaml`이 포트를 `127.0.0.1`에만 연다. 컨테이너 안의 서버는 `0.0.0.0:8000`에서 듣지만
  밖으로 나가는 길은 그 포트 하나다.
- **대시보드 경로(`Transport._origin`, `server/transport.py`).** `Host`가 `localhost`나 `127.0.0.1`의 이 서버
  포트(컨테이너의 게시 포트 `FORTEACHERS_PUBLISHED_PORT` 포함, 개발용 1420·5173)여야 하고,
  `Sec-Fetch-Site: cross-site` 요청은 거절한다(403 `origin_rejected`). 쓰기 요청은 `Origin`도 같은 목록이어야
  한다(403 `csrf_rejected`). 다른 사이트의 페이지가 선생님 브라우저를 통해 이 서버를 부르지 못하게 하는 검사다.
- **에이전트 경로(`Handler._agent`, `server/app.py`).** `Authorization: Bearer <토큰>`이 `data/agent-token`과
  같아야 하고, 브라우저가 보낸 요청(`Sec-Fetch-Site`나 `Origin` 헤더가 있는 요청)은 토큰이 맞아도 거절한다
  (401 `agent_token_required`). 토큰은 서버가 처음 켜질 때 만들어 600 권한으로 쓴다(`_agent_token`). 같은
  컴퓨터의 작업자가 그 파일을 읽는다.
- **`/api/health`**만 검사 없이 답한다.
- **에이전트의 답은 믿지 않는다.** 스키마와 검산을 통과한 것만 해설지에 들어간다. 검사가 보지 못하는 것은 문장의
  교육적인 질이고, 그래서 초안은 선생님 승인을 거친다.
- **작업자 쪽.** `claude -p`는 도구 없이, `codex exec`는 읽기 전용으로 빈 임시 폴더에서 돈다. 문항 글과 이미지가
  지시문과 섞여 들어가므로, 문제지에 적힌 글이 작업자의 컴퓨터에서 무언가를 실행하게 할 길을 두지 않는다. 스킬로
  직접 답하는 에이전트는 그 에이전트의 권한대로 움직인다.
- **에이전트 샌드박스.** 에이전트가 자기 샌드박스(Codex, Claude Code) 안에서 `./ft`를 실행하면 서버 연결이나 Docker
  소켓이 막힐 수 있다. `agent/reach.py`는 그것을 알아보기만 하고(환경 변수와 연결 오류의 종류) 샌드박스를 우회하지
  않는다. 허용은 선생님이 에이전트 설정에서 한다([SETUP](SETUP.md#에이전트-샌드박스-안에서)). 오류 출력에는 토큰
  값을 쓰지 않는다. `./ft next`·`answer`와 해설지 명령이 쓰는 파일은 기본으로 저장소 안 `.forteachers/`에 있다
  (`export -o`, `page ID 쪽 파일`, `--log`는 사용자가 정한 곳에 쓴다). 읽는 것은 연결 정보 `data/agent-token`이다.
- **렌더러 격리.** 올린 파일을 읽는 LibreOffice·HEIC 디코더와 Typst는 `server/sandbox.py`로 감싼다(macOS는
  `sandbox-exec`, Linux는 bubblewrap). 컨테이너 안에서는 bubblewrap에 필요한 권한이 없어 `FORTEACHERS_SANDBOX=off`로
  끄고, 컨테이너 자체를 경계로 삼는다(한 사람, 자기 파일, 이 컴퓨터에만 열린 포트).

## 5. 데이터 (`./data`)

Docker로 실행하면 저장소의 `./data`, Docker 없이 실행하면 `server/data`(또는 `FORTEACHERS_DATA_PATH`)다. 둘 다
git에서 제외된다.

| 경로 | 내용 |
|---|---|
| `agent-token` | 작업자 토큰 |
| `app.sqlite3` | 해설지, 올린 원본과 쪽 이미지, 작업, 판본, 해설·쪽 읽기 재사용 캐시, 피드백 기록(`server/database.py`) |
| `runs.sqlite3` | 엔진의 실행 기록과 선생님 스타일(`store.RunStore`) |
| `budget.sqlite3` | API 키 모드의 월 지출 장부 |
| `inputs/` | 엔진이 내용 해시로 저장한 문항 글 |
| `harness/` | 엔진 출력. `rejected/`에 반려된 단계 출력 |
| `tmp/` | 생성 중의 임시 그림 파일 |

`.forteachers/usage.jsonl`은 작업자의 사용량 기록이다. `.forteachers/requests/`(저장소 루트, git 제외)는 `./ft next`가 내려놓은 요청 파일이고 `./ft answer`가 지운다.

## 6. 검증

- `bash scripts/verify.sh`: ruff, tsc, biome, vitest, vite build, 서버 unittest, 엔진·평가 도구 unittest. 모델
  호출은 없다. 에이전트 경로는 `engine/test_agent_provider.py`와 `server/tests/test_agent_flow.py`가
  다루고, `./ft`의 출력(파이프일 때의 글, 샌드박스 진단, 한국어 인자 오류)은 `server/tests/test_agent_reach.py`와
  `test_agent_term.py`가 다룬다.
- `bash scripts/e2e.sh`: 유즈케이스마다 오프라인 서버(`scripts/offline_server.py`, 실제 앱 + 결정적 가짜
  생성기)를 띄워 브라우저로 돌린다. 기준은 `docs/product/USE_CASES.md`.
- `scripts/smoke_client.py <서버 주소>`: `replay` 작업자와 함께, 모델 없이 문항 추가부터 PDF까지 한 번 돈다.
  `scripts/docker_smoke.sh`는 이미지 빌드부터 같은 일을 한다.
- 실제 모델 평가는 `experiments/live_eval/`에 있고 실행마다 승인이 필요하다.
