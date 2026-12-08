# 설치와 설정

[README](../README.md)의 빠른 시작으로 충분하지 않을 때 보는 문서입니다. 에이전트별 연결 방법, 명령 전체, API 키 모드,
환경 변수를 모았습니다.

## 필요한 것

| 무엇 | 설명 |
|---|---|
| **Docker** | Docker Desktop이나 OrbStack. 서버와 문서 도구가 컨테이너 하나에 들어 있습니다. |
| **git, python3** | python3은 macOS(Xcode 명령줄 도구)와 대부분의 Linux에 이미 있습니다. 작업자는 표준 라이브러리만 씁니다. |
| **AI 에이전트 하나** | 로그인된 Claude Code CLI(`claude`), 로그인된 Codex CLI(`codex`), 또는 셸을 쓸 수 있는 다른 에이전트(Antigravity 등) |

- macOS와 Linux에서 씁니다. Windows는 WSL2에서 될 것으로 보지만 확인하지 않았습니다.
- 이미지가 큽니다(LibreOffice 포함). 게시된 이미지를 받지 못하면 그 자리에서 빌드하며 시간이 걸립니다.

## 에이전트 연결

서버가 낸 단계 요청에 답하는 길은 둘이고, 둘 다 같은 대기열과 같은 검사를 씁니다.

1. **작업자(`./ft up`, `./ft worker`)**: 요청을 받아 `claude -p`나 `codex exec`를 빈 임시 폴더에서 한 번 실행하고,
   스키마에 맞는 JSON을 서버에 돌려줍니다. 서버가 단계마다 권하는 모델 급(Haiku·Sonnet·Opus, 노력 수준)을 힌트로
   주면 작업자가 가진 모델에 맞춥니다.
2. **에이전트가 직접(스킬)**: 셸을 쓸 수 있는 에이전트가 [`skills/forteachers/SKILL.md`](../skills/forteachers/SKILL.md)를
   따라 `./ft next`로 요청을 파일로 받고, `answer.json`을 써서 `./ft answer`로 보냅니다.

### Claude Code

`claude` 명령이 설치되어 있고 로그인돼 있으면 `./ft up`만 하면 됩니다. 작업자는 요청마다 `claude -p`를 도구·설정·MCP
없이 빈 폴더에서 실행합니다. 모든 단계를 한 모델로 하려면 `./ft up --model sonnet`처럼 지정합니다.

Claude Code 대화 안에서 직접 맡기려면 이 폴더를 열고 "해설 만들어 줘"라고 하면 됩니다. [`AGENTS.md`](../AGENTS.md)와
스킬을 읽고 `./ft next` / `./ft answer`를 반복합니다.

### Codex

`codex` 명령이 로그인돼 있으면 `./ft up --backend codex`(또는 `claude`가 없으면 그냥 `./ft up`)입니다. 작업자는
`codex exec`를 읽기 전용 샌드박스로 빈 폴더에서 실행합니다. Codex 대화 안에서 맡길 때도 스킬을 따릅니다. Codex
작업자는 모델 힌트를 쓰지 않습니다(`--model`로 지정하지 않으면 Codex의 기본 모델).

### Antigravity와 그 밖의 에이전트

`./ft server`로 서버만 켠 뒤(`claude`·`codex`가 없으면 `./ft up`도 같은 일을 합니다), 에이전트를 직접 열어 이 폴더에서
"해설 만들어 줘"라고 합니다. 에이전트가 스킬을 따라 요청을 받고 답합니다. 이 프로그램이 Antigravity를 대신
실행하지는 않습니다.

`data/agent-token`은 작업자가 서버에 자신을 증명하는 값입니다. 공유하지 마세요. 자료는 모두 `./data`에 있으니, 옮기거나
백업하려면 이 폴더를 통째로 복사하고 지우려면 `./data`를 지우면 됩니다.

에이전트가 10분 안에 요청을 가져가지 않으면 작업은 "에이전트를 연결해 달라"는 안내와 함께 끝납니다.

## 명령

| 명령 | 하는 일 |
|---|---|
| `./ft up` | 서버를 켜고 대시보드를 연 뒤 작업자 실행(`claude`나 `codex`가 있을 때). 뒤에 작업자 옵션을 붙일 수 있음 |
| `./ft server` | 서버만 켬 |
| `./ft worker [--backend claude\|codex] [--model 이름] [--parallel N]` | 작업자만 실행. 기본은 `claude`가 있으면 claude, 없으면 codex, 동시에 2개 |
| `./ft down` | 서버 끄기(데이터는 `./data`에 남음) |
| `./ft logs` · `./ft doctor` | 서버 로그 보기 · Docker, 서버, 연결 정보, CLI 점검 |
| `./ft update` | 새 버전 받기(`git pull` 후 이미지 갱신) |
| `./ft report` · `./ft usage` | 단계·문항별 사용량 · 지금 구독 사용률(모델 호출 없음) |
| `./ft next` / `./ft answer <id> <파일>` | 에이전트용: 요청 하나를 파일로 받기 / 답 보내기 |
| `./ft list` · `new` · `open` · `save` · `read` · `make` · `job` · `page` · `export` · `versions` · `restore` | 에이전트용: 대시보드에서 하는 일을 셸에서(`agent/desk.py`). `./ft help`에 묶음별 설명 |

## API 키로 쓰기

구독 대신 자기 API 키로 돌릴 수도 있습니다(비용은 본인 부담). 이 모드에서는 작업자가 필요 없고, 엔진의 가격
장부가 월 지출을 `FORTEACHERS_API_MONTHLY_MICRO_USD`(기본 20000000 = $20) 아래로 막습니다.

```bash
FORTEACHERS_PROVIDER=anthropic ANTHROPIC_API_KEY=... ./ft server
```

`openai`와 `OPENAI_API_KEY`도 같습니다.

## 환경 변수

### `./ft`와 `compose.yaml`이 읽는 것

| 환경 변수 | 기본값 | 설명 |
|---|---|---|
| `FORTEACHERS_PORT` | 8030 | 대시보드 포트(이 컴퓨터에만 열림) |
| `FORTEACHERS_PROVIDER` | `agent` | `agent`: 내 에이전트가 답함. `anthropic`·`openai`: 내 API 키 |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` | 없음 | API 키 모드에서만 |
| `FORTEACHERS_VERSION` | `latest` | 받을 이미지 태그 |
| `FT_BUILD` | 0 | `1`이면 이미지를 받지 않고 여기서 빌드 |
| `FT_NO_OPEN` | 0 | `1`이면 브라우저를 열지 않음 |

### 작업자(`agent/worker.py`)가 읽는 것

| 환경 변수 | 기본값 | 설명 |
|---|---|---|
| `FORTEACHERS_URL` | `http://127.0.0.1:8030` | 서버 주소 |
| `FORTEACHERS_TOKEN` | `data/agent-token`의 값 | 작업자 토큰 |
| `FORTEACHERS_DATA_PATH` | `./data`, 없으면 `server/data` | 토큰을 찾을 데이터 폴더 |
| `FORTEACHERS_WORKER` | `skill` | `./ft next`·`answer`의 작업자 이름 |

### 서버(`server/config.py`)가 읽는 것

`compose.yaml`은 이 가운데 `FORTEACHERS_AGENT_WAIT`, `FORTEACHERS_API_MONTHLY_MICRO_USD`, `FORTEACHERS_PREPARE`,
`FORTEACHERS_PROBLEM_WORKERS`만 셸에서 컨테이너로 넘깁니다. 나머지를 Docker에서 바꾸려면 `compose.yaml`의
`environment`에 줄을 더하세요. Docker 없이 실행하면 셸 환경 변수 그대로입니다.

| 환경 변수 | 기본값 | 설명 |
|---|---|---|
| `FORTEACHERS_AGENT_WAIT` | 600 | 요청을 가져갈 에이전트를 기다리는 시간(초) |
| `FORTEACHERS_API_MONTHLY_MICRO_USD` | 20000000 | API 키 모드의 월 지출 상한(백만분의 1달러) |
| `FORTEACHERS_MODEL_PROFILE` | `claude` (`openai`면 `standard`) | 단계별 모델 배치. `agent`에서는 작업자에게 주는 힌트 |
| `FORTEACHERS_PREPARE` | 0 | `1`이면 문항을 읽는 대로 초안을 미리 만듦(구독을 묻지 않고 쓰므로 기본은 끔) |
| `FORTEACHERS_PROBLEM_WORKERS` | 4 | 한 작업에서 동시에 만드는 문항 수 |
| `FORTEACHERS_READ_WORKERS` | 10 | 동시에 읽는 쪽 수 |
| `FORTEACHERS_TEXT_PROBLEMS` | 0 | `1`이면 글자 있는 PDF를 쪽 이미지 대신 텍스트 층에서 읽음 |
| `FORTEACHERS_JOB_RETRY` | 1 | `0`이면 일시적 실패를 다시 시도하지 않음 |
| `FORTEACHERS_METHOD_CHECK` | 끔 | `1`이면 단계마다 쓴 방법을 따로 분류해 대상 학년 밖 방법을 거부(실험) |
| `FORTEACHERS_DISK_MIN_MB` | 1024 | 데이터 폴더에 남아야 할 공간. 모자라면 상태에 표시 |
| `FORTEACHERS_HOST`, `FORTEACHERS_DATA_PATH` | `127.0.0.1`, `server/data` | Docker 없이 실행할 때의 주소와 데이터 폴더(이때 `FORTEACHERS_PORT` 기본은 8000) |

컨테이너 안에서는 문서 렌더러를 bubblewrap으로 감싸지 않습니다(`FORTEACHERS_SANDBOX=off`). 컨테이너가 경계입니다.

## 저장소 구조

| 경로 | 내용 |
|---|---|
| `ft`, `compose.yaml`, `Dockerfile` | 실행 스크립트와 컨테이너 |
| `agent/` | 선생님 쪽 작업자(`worker.py`)와 셸 명령(`desk.py`). 표준 라이브러리만 씀 |
| `skills/forteachers/SKILL.md`, `AGENTS.md` | 에이전트가 직접 답할 때 따르는 지침 |
| `src/` | 대시보드(React 18 + Vite, TypeScript) |
| `server/` | Python 3.12 서버(표준 라이브러리 HTTP + SQLite): 해설지, 작업(`jobs.py`), 생성 연결(`harness.py`), 편집 재검산, 내보내기(PDF·Word·HWPX), 스타일 |
| `engine/` | 생성 엔진: 단계, CAS 검산, 교육과정·방법 목록, 그림 장면, 에이전트 대기열(`agent_provider.py`) |
| `experiments/` | 실제 모델 평가 도구(`live_eval/`), 검수용 골든셋(`golden/`), 시제품 |
| `e2e/` | 유즈케이스 E2E(`docs/product/USE_CASES.md` 기준) |
| `scripts/` | `verify.sh`(단일 검증), `e2e.sh`, `offline_server.py`, 모델 없는 스모크 |
| `docs/` | 구조, 결정 기록(ADR), 제품 명세, 실측 보고서 |
