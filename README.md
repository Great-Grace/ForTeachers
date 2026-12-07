# ForTeachers

**수학 문제지를 올리면, 검산을 통과한 해설지 초안을 만들어 주는 선생님용 프로그램.**

- 📄 **올리는 것:** PDF(글자 있는 것·스캔), 사진, 한글(HWP·HWPX), Word, 직접 입력
- ✍️ **만드는 것:** 문항별 해설 초안 → 선생님이 확인·수정·승인 → PDF·Word·한글(HWPX)로 내보내기
- ✅ **믿을 수 있게:** 모델이 쓴 풀이를 CAS(sympy) 검산과, 풀이를 보지 않고 따로 구한 독립 풀이로 확인해 통과한
  것만 해설로 냅니다.
- 🏠 **내 컴퓨터에서:** 계정도, 로그인도, 우리 쪽 서버도 없습니다. 해설을 쓰는 모델 작업은 선생님이 이미 구독하는
  AI(Claude Code, Codex 등)가 맡습니다.

현재 판은 **v0.2.0**입니다. 바뀐 점은 [CHANGELOG](CHANGELOG.md)에 있습니다.

## 목차

- [빠른 시작](#빠른-시작) · [필요한 것](#필요한-것) · [어떻게 움직이나](#어떻게-움직이나) · [명령](#명령)
- [확인하는 것과 못 하는 것](#확인하는-것과-못-하는-것) · [쓰는 에이전트별 방법](#쓰는-에이전트별-방법)
- [데이터와 개인정보](#데이터와-개인정보) · [고급 설정](#고급-설정) · [개발자에게](#개발자에게) · [라이선스](#라이선스)

## 빠른 시작

```bash
git clone https://github.com/Great-Grace/ForTeachers.git
cd ForTeachers
./ft up
```

1. `./ft up`이 Docker로 서버를 켜고 브라우저에서 `http://localhost:8030`을 엽니다.
2. 같은 터미널에서 작업자가 Claude Code나 Codex로 요청에 답하기 시작합니다.
3. 대시보드에서 문제지를 올리고(파일이 없으면 **예제 문제지로 해 볼게요**) **해설 만들기**를 누릅니다.

멈출 때는 터미널에서 `Ctrl-C`, 서버까지 끄려면 `./ft down`입니다.

## 필요한 것

| 무엇 | 설명 |
|---|---|
| **Docker** | Docker Desktop이나 OrbStack. 서버와 문서 도구가 컨테이너 하나에 들어 있습니다. |
| **git, python3** | python3은 macOS(Xcode 명령줄 도구)와 대부분의 Linux에 이미 있습니다. 작업자는 표준 라이브러리만 씁니다. |
| **AI 에이전트 하나** | 로그인된 Claude Code CLI(`claude`), 로그인된 Codex CLI(`codex`), 또는 셸을 쓸 수 있는 다른 에이전트(Antigravity 등) |

- macOS와 Linux에서 씁니다. Windows는 WSL2에서 될 것으로 보지만 확인하지 않았습니다.
- 이미지가 큽니다(LibreOffice 포함). 게시된 이미지를 받지 못하면 그 자리에서 빌드하며 시간이 걸립니다.

## 어떻게 움직이나

```
 선생님 컴퓨터
 ┌──────────────────────────────────────────────────────────────────┐
 │  브라우저 ── http://localhost:8030 ──┐                           │
 │                                      ▼                           │
 │   ┌─ Docker 컨테이너 (127.0.0.1:8030에만 열림) ──────────────┐   │
 │   │ 대시보드 + API + 검산(sympy) + 문서 도구                 │   │
 │   │ (pandoc, Typst, LibreOffice, 글꼴)                       │   │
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

서버는 일을 **단계 요청**으로 나눠 대기열에 올립니다.

| 언제 | 단계 |
|---|---|
| 문제지를 읽을 때 | 쪽 읽기(`transcribe`) · 그림·표 위치 찾기(`locate`) |
| 해설을 만들 때 | 조건 추출(`extract`) → 독립 풀이(`crosscheck`) → 풀이 탐색(`explore`) → **검산(모델 없이 sympy)** → 해설 문장(`narrate`) → 그림(`illustrate`) |
| 그 밖에 | 방법 분류(`classify`) · 블록 수정(`revise`) |

요청에 답하는 길은 둘이고, 둘 다 같은 대기열과 같은 검사를 씁니다.

1. **작업자(`./ft up`, `./ft worker`)**: 요청을 받아 `claude -p`나 `codex exec`를 빈 임시 폴더에서 한 번 실행하고,
   스키마에 맞는 JSON을 서버에 돌려줍니다. 서버가 단계마다 권하는 모델 급(Haiku·Sonnet·Opus, 노력 수준)을 힌트로
   주면 작업자가 가진 모델에 맞춥니다.
2. **에이전트가 직접(스킬)**: 셸을 쓸 수 있는 에이전트가 [`skills/forteachers/SKILL.md`](skills/forteachers/SKILL.md)를
   따라 `./ft next`로 요청을 파일로 받고, `answer.json`을 써서 `./ft answer`로 보냅니다.

서버는 누가 답했든 형식(JSON 스키마)과 수학(CAS 검산, 독립 풀이와 답 대조)을 검사합니다. 반려한 답은 이유
(`repair_feedback`)를 붙여 그 단계에 다시 냅니다. 대시보드 위쪽에 에이전트 연결 상태가 보이고, 연결되지 않았을
때는 실행할 명령을 알려 줍니다.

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

## 확인하는 것과 못 하는 것

### 확인하는 것

- **정답:** 모델의 말이 아니라 CAS 검산과 독립 풀이의 답으로 확인합니다. 자동 검증되거나 독립 풀이와 일치한
  풀이만 해설로 내고, 문항마다 검증 수준을 표시합니다. 검증하지 못하면 해설을 내지 않고 이유와 다음 할 일을
  보여 줍니다.
- **해설 문장:** 수식은 닫힌 관계식이 참인지, 문장은 분량·말투·단계 대응을 검사합니다.
- **학년:** 해설 대상(2022 개정 교육과정 학년·학기)보다 높은 개념을 쓴 풀이는 거부합니다.
- **그림:** 함수 그래프는 검증된 식에서 코드가 그립니다. 그림이 필요한 문항은 그림에서 읽은 조건을 선생님이
  확인해야 승인할 수 있습니다.
- **승인:** 증명 문항은 단계별 확인 항목을 모두 체크해야 승인됩니다. 선생님이 해설을 고치면 승인이 풀리고, 고친
  수식은 다시 검산합니다.

### 실측(에이전트 경로)

2026-12-08, Claude Code 작업자(`--parallel 4`, Sonnet·Haiku)로 실제 수능 수학 원본 PDF를 처음부터 끝까지 돌렸습니다.

| 시험 | 쪽 읽기 | 그림 찾기 | 해설 초안 | 정답표 일치 |
|---|---|---|---|---|
| 2027학년도 수능 | 46/46 문항 | 8/8 | 46/46 | 46/46 |
| 2026학년도 수능 | 46/46 문항 | 8/8 | 44/46 | 44/44 |

- 2026의 초안 2개가 빠진 원인은 검사 코드의 버그였고 고쳤습니다(실제 모델로는 다시 재지 않음).
- 한 해에 약 280회 호출, 30~40분이 걸렸습니다.
- `docs/reports/`의 다른 보고서는 호스팅 서비스 시절 API 경로에서 잰 값입니다.

### 못 하는 것, 알아 둘 것

- **검사는 오답을 막지만 해설의 질은 에이전트에 따라 다릅니다.** 같은 문항도 어떤 AI가 답했느냐에 따라 문장과
  통과율이 달라집니다. 확인한 에이전트는 Claude Code이고, Codex 작업자와 Antigravity의 스킬 실행은 실제 구독으로
  돌려 보지 않았습니다.
- **읽은 결과는 선생님이 원문과 비교해 확인해야 합니다.** 손글씨 판독 정확도는 재지 않았습니다.
- **입체 도형과 일부 보조선 그림은 만들지 못합니다**([FIGURE_THEME_EVAL](docs/reports/FIGURE_THEME_EVAL.md)).
- **긴 문제지는 구독 사용 한도를 빨리 씁니다.** 한도에 닿으면 작업이 그 이유로 멈추고, 풀린 뒤 남은 문항을 다시
  만들면 됩니다.
- 에이전트가 10분 안에 요청을 가져가지 않으면 작업은 "에이전트를 연결해 달라"는 안내와 함께 끝납니다.
- Codex 작업자는 모델 힌트를 쓰지 않습니다(`--model`로 지정하지 않으면 Codex의 기본 모델).
- 호스팅된 데모는 없습니다.

## 쓰는 에이전트별 방법

<details open>
<summary><b>Claude Code</b></summary>

`claude` 명령이 설치되어 있고 로그인돼 있으면 `./ft up`만 하면 됩니다. 작업자는 요청마다 `claude -p`를 도구·설정·MCP
없이 빈 폴더에서 실행합니다. 모든 단계를 한 모델로 하려면 `./ft up --model sonnet`처럼 지정합니다.

Claude Code 대화 안에서 직접 맡기려면 이 폴더를 열고 "해설 만들어 줘"라고 하면 됩니다. [`AGENTS.md`](AGENTS.md)와
[`skills/forteachers/SKILL.md`](skills/forteachers/SKILL.md)를 읽고 `./ft next` / `./ft answer`를 반복합니다.

</details>

<details>
<summary><b>Codex</b></summary>

`codex` 명령이 로그인돼 있으면 `./ft up --backend codex`(또는 `claude`가 없으면 그냥 `./ft up`)입니다. 작업자는
`codex exec`를 읽기 전용 샌드박스로 빈 폴더에서 실행합니다. Codex 대화 안에서 맡길 때도 위와 같이 스킬을 따릅니다.

</details>

<details>
<summary><b>Antigravity와 그 밖의 에이전트</b></summary>

`./ft server`로 서버만 켠 뒤(`claude`·`codex`가 없으면 `./ft up`도 같은 일을 합니다), 에이전트를 직접 열어 이 폴더에서
"해설 만들어 줘"라고 합니다. 에이전트가 `skills/forteachers/SKILL.md`를 따라 요청을 받고 답합니다. 이 프로그램이
Antigravity를 대신 실행하지는 않습니다.

</details>

## 데이터와 개인정보

- **모두 이 폴더의 `./data`에만 있습니다.** 문제지, 해설지, 판본, 스타일, 작업 기록이 여기 있습니다. 지우려면
  `./data`를 지우고, 옮기거나 백업하려면 이 폴더를 통째로 복사하세요. 컨테이너는 이 컴퓨터의 `127.0.0.1`에만
  포트를 엽니다.
- **문항 글과 쪽·그림 이미지는 답하는 AI로 갑니다.** 어떤 AI로 가는지는 선생님이 연결한 에이전트가 정하고, 그
  구독의 약관과 데이터 정책이 적용됩니다. 학생 이름 같은 개인정보가 적힌 문제지는 올리기 전에 가려 주세요.
- **이 프로그램은 사용 기록을 어디에도 보내지 않습니다.**
- `data/agent-token`은 작업자가 서버에 자신을 증명하는 값입니다. 공유하지 마세요.

## 고급 설정

### API 키로 쓰기

구독 대신 자기 API 키로 돌릴 수도 있습니다(비용은 본인 부담). 이 모드에서는 작업자가 필요 없고, 엔진의 가격
장부가 월 지출을 `FORTEACHERS_API_MONTHLY_MICRO_USD`(기본 20000000 = $20) 아래로 막습니다.

```bash
FORTEACHERS_PROVIDER=anthropic ANTHROPIC_API_KEY=... ./ft server
```

`openai`와 `OPENAI_API_KEY`도 같습니다.

### 환경 변수

<details>
<summary><b><code>./ft</code>와 <code>compose.yaml</code>이 읽는 것</b></summary>

| 환경 변수 | 기본값 | 설명 |
|---|---|---|
| `FORTEACHERS_PORT` | 8030 | 대시보드 포트(이 컴퓨터에만 열림) |
| `FORTEACHERS_PROVIDER` | `agent` | `agent`: 내 에이전트가 답함. `anthropic`·`openai`: 내 API 키 |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` | 없음 | API 키 모드에서만 |
| `FORTEACHERS_VERSION` | `latest` | 받을 이미지 태그 |
| `FT_BUILD` | 0 | `1`이면 이미지를 받지 않고 여기서 빌드 |
| `FT_NO_OPEN` | 0 | `1`이면 브라우저를 열지 않음 |

</details>

<details>
<summary><b>작업자(<code>agent/worker.py</code>)가 읽는 것</b></summary>

| 환경 변수 | 기본값 | 설명 |
|---|---|---|
| `FORTEACHERS_URL` | `http://127.0.0.1:8030` | 서버 주소 |
| `FORTEACHERS_TOKEN` | `data/agent-token`의 값 | 작업자 토큰 |
| `FORTEACHERS_DATA_PATH` | `./data`, 없으면 `server/data` | 토큰을 찾을 데이터 폴더 |
| `FORTEACHERS_WORKER` | `skill` | `./ft next`·`answer`의 작업자 이름 |

</details>

<details>
<summary><b>서버(<code>server/config.py</code>)가 읽는 것</b></summary>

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

</details>

## 개발자에게

| 읽을 것 | 내용 |
|---|---|
| [CONTRIBUTING.md](CONTRIBUTING.md) | 개발 환경, 검증, 기여 규칙 |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 구성 요소와 흐름 |
| [ADR-015](docs/adr/015-local-agent-driven.md) | 지금 구조(로컬 + 선생님의 에이전트)로 바꾼 이유 |
| [docs/README.md](docs/README.md) | 문서 전체 목록 |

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

```bash
bash scripts/verify.sh   # 마지막 줄이 ALL CHECKS PASSED
bash scripts/e2e.sh      # 브라우저 유즈케이스(모델 호출 없음)
```

## 문제·제안·보안

- **버그와 제안:** [이슈](https://github.com/Great-Grace/ForTeachers/issues)로 알려 주세요. 문항이 필요하면 직접
  만든 문항으로 재현해 주세요. 시험지·교재 문항이나 학생 이름이 보이는 화면은 올리지 마세요.
- **보안 문제:** [SECURITY.md](SECURITY.md)대로 비공개로 알려 주세요.
- **코드 기여:** [CONTRIBUTING.md](CONTRIBUTING.md)를 먼저 봐 주세요.

## 라이선스

[LICENSE](LICENSE): Apache License 2.0에 Commons Clause 조건을 더한 것입니다.

- ✅ 누구나 쓰고, 고치고, 나눌 수 있습니다. 학원·학교·과외처럼 돈을 받는 수업 일에 써도 됩니다.
- ❌ 이 소프트웨어 자체를 팔거나, 가치가 주로 이 소프트웨어에서 나오는 제품·호스팅 서비스를 파는 것은 안 됩니다.
- 이 제한 때문에 OSI가 정의한 오픈 소스가 아니라 "소스 공개(source-available)" 소프트웨어입니다.

함께 들어 있는 글꼴(`server/fonts/`, `src/fonts/`)은 SIL Open Font License이고 라이선스 파일이 옆에 있습니다.
그 밖의 제3자 구성 요소는 [NOTICE](NOTICE)에 적었습니다.
