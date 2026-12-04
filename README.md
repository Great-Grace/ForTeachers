# ForTeachers

수학 문제지(PDF·스캔·사진·한글·Word·직접 입력)를 올리면 문항별 해설 초안을 만들고, 선생님이 확인·수정·승인한
뒤 PDF·Word·한글(HWPX)로 내보내는 프로그램입니다. GitHub에서 받아 자기 컴퓨터에서 혼자 씁니다. 해설을 쓰는
모델 작업은 선생님이 이미 구독하는 AI(Claude Code, Codex 등)가 맡고, 이 프로그램은 그 답을 CAS(sympy) 검산과
독립 풀이로 확인해 통과한 것만 해설지에 넣습니다. 계정도, 로그인도, 우리 쪽 서버도 없습니다.

현재 판은 v0.1.0입니다. 바뀐 점은 [CHANGELOG](CHANGELOG.md)에 있습니다.

## 빠른 시작

```bash
git clone https://github.com/Great-Grace/ForTeachers.git
cd ForTeachers
./ft up
```

`./ft up`은 Docker로 서버를 켜고 `http://localhost:8030`을 연 뒤, 이 터미널에서 Claude Code나 Codex로 요청에
답하기 시작합니다. 대시보드에서 문제지를 올리고(파일이 없으면 "예제 문제지로 해 볼게요") "해설 만들기"를 누르면
됩니다. 멈출 때는 터미널에서 Ctrl-C, 서버까지 끄려면 `./ft down`입니다.

## 필요한 것

- **Docker**: Docker Desktop이나 OrbStack. 서버와 문서 도구가 컨테이너 하나에 들어 있습니다.
- **git, python3**: python3은 macOS(Xcode 명령줄 도구)와 대부분의 Linux에 이미 있습니다. 작업자는 표준
  라이브러리만 씁니다.
- **AI 에이전트 하나**: 로그인된 Claude Code CLI(`claude`), 로그인된 Codex CLI(`codex`), 또는 셸을 쓸 수 있는
  다른 에이전트(Antigravity 등).
- macOS와 Linux에서 씁니다. Windows는 WSL2에서 될 것으로 보지만 확인하지 않았습니다.

알아 둘 것:

- 이미지가 큽니다(LibreOffice와 PaddleOCR 포함). 게시된 이미지를 받지 못하면 그 자리에서 빌드하며 시간이
  걸립니다.
- 그림 영역을 찾는 레이아웃 모델(약 212MB)은 처음 쓸 때 `./data/models`로 내려받습니다.

## 어떻게 움직이나

```
 선생님 컴퓨터
 ┌──────────────────────────────────────────────────────────────────┐
 │  브라우저 ── http://localhost:8030 ──┐                           │
 │                                      ▼                           │
 │   ┌─ Docker 컨테이너 (127.0.0.1:8030에만 열림) ──────────────┐   │
 │   │ 대시보드 + API + 검산(sympy) + 문서 도구                 │   │
 │   │ (pandoc, Typst, LibreOffice, PaddleOCR 레이아웃, 글꼴)   │   │
 │   │ 단계 요청 대기열 ◀── 생성 엔진                           │   │
 │   └────────▲──────────────────────────────┬─────────────────┘   │
 │            │ 답(JSON)                     │ 단계 요청            │
 │            │                              ▼                      │
 │   ./ft worker (agent/worker.py)   또는   에이전트가 직접         │
 │   claude -p / codex exec 를 요청마다     ./ft next → answer.json │
 │   한 번 실행                             → ./ft answer           │
 │            │                              │                      │
 └────────────┼──────────────────────────────┼──────────────────────┘
              ▼                              ▼
        선생님이 구독하는 AI (Anthropic, OpenAI, Google 등)
```

"해설 만들기"를 누르면 서버가 문항마다 일을 단계 요청으로 나눕니다: 조건 추출(extract) → 독립 풀이(crosscheck)
→ 풀이 탐색(explore) → 검산(verify, 모델 없이 sympy) → 해설 문장(narrate). 쪽 읽기(transcribe), 그림(illustrate),
분류(classify), 블록 수정(revise)도 같은 방식입니다. 요청은 서버 안 대기열에서 기다리고, 답하는 길은 둘입니다.

1. **작업자(`./ft up`, `./ft worker`)**: 요청을 받아 `claude -p`나 `codex exec`를 빈 임시 폴더에서 한 번
   실행하고, 스키마에 맞는 JSON을 서버에 돌려줍니다. 서버가 단계마다 권하는 모델 급(Haiku·Sonnet·Opus, 노력 수준)을
   힌트로 주면 작업자가 가진 모델에 맞춥니다.
2. **에이전트가 직접(스킬)**: 셸을 쓸 수 있는 에이전트가 `skills/forteachers/SKILL.md`를 따라 `./ft next`로
   요청을 파일로 받고, `answer.json`을 써서 `./ft answer`로 보냅니다.

대시보드 위쪽에 에이전트가 연결됐는지 표시되고, 연결되지 않았을 때는 실행할 명령을 알려 줍니다. 두 길은 같은 대기열과 같은 검사를 씁니다. 서버는 누가 답했는지와 상관없이 형식(JSON 스키마)과 수학(CAS 검산,
독립 풀이와 답 대조)을 검사하고, 반려한 답은 이유(`repair_feedback`)를 붙여 그 단계의 다음 요청으로 다시 냅니다.

| 명령 | 하는 일 |
|---|---|
| `./ft up` | 서버를 켜고 대시보드를 연 뒤 작업자를 실행(`claude`나 `codex`가 있을 때). 뒤에 작업자 옵션을 붙일 수 있음 |
| `./ft server` | 서버만 켬 |
| `./ft worker [--backend claude\|codex] [--model 이름] [--parallel N]` | 작업자만 실행. 기본은 `claude`가 있으면 claude, 없으면 codex, 동시에 2개 |
| `./ft next` / `./ft answer <id> <파일>` | 에이전트용: 요청 하나를 파일로 받기 / 답 보내기 |
| `./ft list` · `new` · `open` · `save` · `read` · `make` · `job` · `page` · `export` · `versions` · `restore` | 에이전트용: 대시보드에서 하는 일을 셸에서(해설지 만들기, 읽고 고치기, 내보내기). `agent/desk.py` |
| `./ft down` | 서버 끄기(데이터는 `./data`에 남음) |
| `./ft logs` | 서버 로그 보기 |
| `./ft update` | 새 버전 받기(`git pull` 후 이미지 갱신) |
| `./ft doctor` | Docker, 서버, 연결 정보, CLI 점검 |

## 확인하는 것과 못 하는 것

확인하는 것:

- 정답은 모델의 말이 아니라 CAS 검산과, 풀이를 보지 않고 따로 구한 독립 풀이의 답으로 확인합니다. 자동
  검증되거나 독립 풀이와 일치한 풀이만 해설로 내고, 문항마다 검증 수준을 표시합니다. 검증하지 못하면 해설을
  내지 않고 이유와 다음 할 일을 보여 줍니다.
- 해설 속 수식은 닫힌 관계식이 참인지, 문장은 분량·말투·단계 대응을 검사합니다.
- 해설 대상(2022 개정 교육과정 학년·학기)보다 높은 개념을 쓴 풀이는 거부합니다.
- 그림이 필요한 문항은 그림에서 읽은 조건을 선생님이 확인해야 승인할 수 있습니다. 증명 문항은 단계별 확인
  항목을 모두 체크해야 승인됩니다.
- 해설 속 함수 그래프는 검증된 식에서 결정론적으로 그립니다.
- 선생님이 해설을 고치면 승인이 풀리고, 고친 수식은 다시 검산합니다.

못 하는 것, 알아 둘 것:

- **검사는 오답을 막지만 해설의 질은 에이전트에 따라 다릅니다.** 같은 문항도 어떤 AI가 답했느냐에 따라 문장과
  통과율이 달라집니다. 저장소의 실측 보고서(`docs/reports/`)는 호스팅 서비스 시절 API 경로에서 잰 값입니다.
  에이전트 경로는 Claude Code 작업자(`--parallel 4`)로 수능형 시험지 한 벌(20쪽)만 쟀습니다: 쪽 읽기 약 1분에
  46문항 번호를 모두 읽었고, 공통 22문항 해설이 모두 나와 정답표와 22/22 일치했으며, 실제 작업 시간은 약
  16분(문항당 요청 약 5개)이었습니다. 그 뒤 고친 것(공통 입력 캐시, 선지 번호 붙이기 등)은 실제 모델로 다시 재지
  않았습니다.
- 확인한 에이전트는 Claude Code입니다. Codex 작업자와 Antigravity의 스킬 실행은 실제 구독으로 돌려 보지
  않았습니다.
- 자동 추출 결과는 선생님이 원문과 비교해 확인해야 합니다. 손글씨 판독 정확도는 재지 않았습니다.
- 입체 도형과 일부 도형 보조선 그림은 만들지 못합니다(`docs/reports/FIGURE_THEME_EVAL.md`).
- 긴 문제지는 구독의 사용 한도를 빨리 씁니다. 한도에 닿으면 작업이 그 이유로 멈추고, 풀린 뒤 남은 문항을 다시
  만들면 됩니다.
- 에이전트가 10분 안에 요청을 가져가지 않으면 작업은 "에이전트를 연결해 달라"는 안내와 함께 끝납니다.
- Codex 작업자는 모델 힌트를 쓰지 않습니다(`--model`로 지정하지 않으면 Codex의 기본 모델).
- 호스팅된 데모는 없습니다.

## 쓰는 에이전트별 방법

### Claude Code

`claude` 명령이 설치되어 있고 로그인돼 있으면 `./ft up`만 하면 됩니다. 작업자는 요청마다 `claude -p`를 도구·
설정·MCP 없이 빈 폴더에서 실행합니다. 모든 단계를 한 모델로 하려면 `./ft up --model sonnet`처럼 지정합니다.

Claude Code 대화 안에서 직접 맡기려면 이 폴더를 열고 "해설 만들어 줘"라고 하면 됩니다. `AGENTS.md`와
`skills/forteachers/SKILL.md`를 읽고 `./ft next` / `./ft answer`를 반복합니다.

### Codex

`codex` 명령이 로그인돼 있으면 `./ft up --backend codex`(또는 `claude`가 없으면 그냥 `./ft up`)입니다. 작업자는
`codex exec`를 읽기 전용 샌드박스로 빈 폴더에서 실행합니다. Codex 대화 안에서 맡길 때도 위와 같이 스킬을 따릅니다.

### Antigravity와 그 밖의 에이전트

`./ft server`로 서버만 켠 뒤(`claude`·`codex`가 없으면 `./ft up`도 같은 일을 합니다), 에이전트를 직접 열어 이
폴더에서 "해설 만들어 줘"라고 합니다. 에이전트가 `skills/forteachers/SKILL.md`를 따라 요청을 받고 답합니다.
이 프로그램이 Antigravity를 대신 실행하지는 않습니다.

## 데이터와 개인정보

- 문제지, 해설지, 판본, 스타일, 작업 기록은 모두 이 폴더의 `./data`에만 있습니다. 컨테이너는 이 컴퓨터의
  `127.0.0.1`에만 포트를 엽니다. 지우려면 `./data`를 지우면 됩니다. "내 계정"의 내 데이터 내려받기는 ZIP 하나를
  만듭니다.
- **문항 글과 쪽·그림 이미지는 답하는 AI로 갑니다.** 어떤 AI로 가는지는 선생님이 연결한 에이전트가 정하고, 그
  구독의 약관과 데이터 정책이 적용됩니다. 학생 이름 같은 개인정보가 적힌 문제지는 올리기 전에 가려 주세요.
- 이 프로그램은 사용 기록을 어디에도 보내지 않습니다.
- `data/agent-token`은 작업자가 서버에 자신을 증명하는 값입니다. 공유하지 마세요.

## 고급 설정

### API 키로 쓰기

구독 대신 자기 API 키로 돌릴 수도 있습니다(비용은 본인 부담).

```bash
FORTEACHERS_PROVIDER=anthropic ANTHROPIC_API_KEY=... ./ft server
```

`openai`와 `OPENAI_API_KEY`도 같습니다. 이 모드에서는 작업자가 필요 없고, 엔진의 가격 장부가 월 지출을
`FORTEACHERS_API_MONTHLY_MICRO_USD`(기본 20000000 = $20) 아래로 막습니다.

### 환경 변수

`./ft`와 `compose.yaml`이 읽는 것:

| 환경 변수 | 기본값 | 설명 |
|---|---|---|
| `FORTEACHERS_PORT` | 8030 | 대시보드 포트(이 컴퓨터에만 열림) |
| `FORTEACHERS_PROVIDER` | `agent` | `agent`: 내 에이전트가 답함. `anthropic`·`openai`: 내 API 키 |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` | 없음 | API 키 모드에서만 |
| `FORTEACHERS_VERSION` | `latest` | 받을 이미지 태그 |
| `FT_BUILD` | 0 | `1`이면 이미지를 받지 않고 여기서 빌드 |
| `FT_NO_OPEN` | 0 | `1`이면 브라우저를 열지 않음 |

작업자(`agent/worker.py`)가 읽는 것: `FORTEACHERS_URL`(서버 주소, 기본 `http://127.0.0.1:8030`),
`FORTEACHERS_TOKEN`(없으면 `data/agent-token`을 읽음), `FORTEACHERS_DATA_PATH`(토큰을 찾을 데이터 폴더),
`FORTEACHERS_WORKER`(`./ft next`·`answer`의 작업자 이름).

서버(`server/config.py`)가 읽는 것. `compose.yaml`은 이 가운데 `FORTEACHERS_AGENT_WAIT`, `FORTEACHERS_API_MONTHLY_MICRO_USD`,
`FORTEACHERS_PREPARE`, `FORTEACHERS_PROBLEM_WORKERS`만 셸에서 컨테이너로 넘깁니다. 나머지를 Docker에서 바꾸려면
`compose.yaml`의 `environment`에 줄을 더해야 합니다. Docker 없이 실행하면 셸 환경 변수 그대로입니다.

| 환경 변수 | 기본값 | 설명 |
|---|---|---|
| `FORTEACHERS_AGENT_WAIT` | 600 | 요청을 가져갈 에이전트를 기다리는 시간(초) |
| `FORTEACHERS_API_MONTHLY_MICRO_USD` | 20000000 | API 키 모드의 월 지출 상한(백만분의 1달러) |
| `FORTEACHERS_MODEL_PROFILE` | `claude` (`openai`면 `standard`) | 단계별 모델 배치. `agent`에서는 작업자에게 주는 힌트 |
| `FORTEACHERS_PREPARE` | 0 | `1`이면 문항을 읽는 대로 초안을 미리 만듦(구독을 묻지 않고 쓰므로 기본은 끔) |
| `FORTEACHERS_PROBLEM_WORKERS` | 4 | 한 작업에서 동시에 만드는 문항 수 |
| `FORTEACHERS_READ_WORKERS` | 10 | 동시에 읽는 쪽 수 |
| `FORTEACHERS_PREFETCH_FIGURES` | 1 | `0`이면 올린 직후 그림 찾기를 하지 않음 |
| `FORTEACHERS_TEXT_PROBLEMS` | 0 | `1`이면 글자 있는 PDF를 쪽 이미지 대신 텍스트 층에서 읽음 |
| `FORTEACHERS_JOB_RETRY` | 1 | `0`이면 일시적 실패를 다시 시도하지 않음 |
| `FORTEACHERS_METHOD_CHECK` | 끔 | `1`이면 단계마다 쓴 방법을 따로 분류해 대상 학년 밖 방법을 거부(실험) |
| `FORTEACHERS_DISK_MIN_MB` | 1024 | 데이터 폴더에 남아야 할 공간. 모자라면 상태에 표시 |
| `FORTEACHERS_HOST`, `FORTEACHERS_DATA_PATH` | `127.0.0.1`, `server/data` | Docker 없이 실행할 때의 주소와 데이터 폴더(이때 `FORTEACHERS_PORT` 기본은 8000) |

컨테이너 안에서는 문서 렌더러를 bubblewrap으로 감싸지 않습니다(`FORTEACHERS_SANDBOX=off`). 컨테이너가 경계입니다.

## 개발자에게

개발 환경, 검증, 기여 규칙은 [CONTRIBUTING.md](CONTRIBUTING.md), 구조는 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md),
이 구조로 바꾼 이유는 [ADR-015](docs/adr/015-local-agent-driven.md), 문서 전체 목록은 [docs/README.md](docs/README.md)에
있습니다.

| 경로 | 내용 |
|---|---|
| `ft`, `compose.yaml`, `Dockerfile` | 실행 스크립트와 컨테이너 |
| `agent/desk.py` | 에이전트가 해설지를 다루는 명령(표준 라이브러리만): 대시보드와 같은 API를 부른다 |
| `agent/worker.py` | 선생님 쪽 작업자(표준 라이브러리만): `claude -p` / `codex exec` 실행, `next`·`answer` |
| `skills/forteachers/SKILL.md`, `AGENTS.md` | 에이전트가 직접 답할 때 따르는 지침 |
| `src/` | 대시보드(React 18 + Vite, TypeScript) |
| `server/` | Python 3.12 서버(표준 라이브러리 HTTP + SQLite): 해설지, 작업(`jobs.py`), 생성 연결(`harness.py`), 에이전트 경로(`routes.py`), 편집 재검산, 내보내기(PDF·Word·HWPX), 스타일 |
| `experiments/solution_space/` | 생성 엔진: 단계, CAS 검산, 교육과정·방법 목록, 그림 장면, 에이전트 대기열(`agent_provider.py`) |
| `experiments/live_eval/`, `experiments/golden/` | 실제 모델 평가 도구와 무료 재생 회귀, 검수용 골든셋 |
| `e2e/` | 유즈케이스 E2E(`docs/product/USE_CASES.md` 기준) |
| `scripts/` | `verify.sh`(단일 검증), `e2e.sh`, `offline_server.py`, 모델 없는 스모크(`smoke_client.py`, `docker_smoke.sh`) |
| `.github/workflows/image.yml` | `v*` 태그에서 컨테이너 이미지 게시 |
| `docs/` | 구조, 결정 기록(ADR), 제품 명세, 실측 보고서 |

```bash
bash scripts/verify.sh   # 마지막 줄이 ALL CHECKS PASSED
bash scripts/e2e.sh      # 브라우저 유즈케이스(모델 호출 없음)
```

## 문제·제안·보안

- 이상한 동작이나 바라는 기능은 [이슈](https://github.com/Great-Grace/ForTeachers/issues)로 알려 주세요. 문항이
  필요하면 직접 만든 문항으로 재현해 주세요. 시험지·교재 문항이나 학생 이름이 보이는 화면은 올리지 마세요.
- 보안 문제는 [SECURITY.md](SECURITY.md)대로 비공개로 알려 주세요.
- 고쳐서 보내 주시려면 [CONTRIBUTING.md](CONTRIBUTING.md)를 먼저 봐 주세요.

## 라이선스

[LICENSE](LICENSE): Apache License 2.0에 Commons Clause 조건을 더한 것입니다.

- 누구나 쓰고, 고치고, 나눌 수 있습니다. 학원·학교·과외처럼 돈을 받는 수업 일에 써도 됩니다.
- 이 소프트웨어 자체를 팔거나, 가치가 주로 이 소프트웨어에서 나오는 제품·호스팅 서비스를 파는 것은 안 됩니다.
- 이 제한 때문에 OSI가 정의한 오픈 소스가 아니라 "소스 공개(source-available)" 소프트웨어입니다.

함께 들어 있는 글꼴(`server/fonts/`, `src/fonts/`)은 SIL Open Font License이고 라이선스 파일이 옆에 있습니다.
그 밖의 제3자 구성 요소는 [NOTICE](NOTICE)에 적었습니다.
