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

## 에이전트 샌드박스 안에서

Codex와 Claude Code는 에이전트가 실행하는 명령을 샌드박스에 넣을 수 있습니다. 샌드박스는 이 컴퓨터의 서버
(`http://127.0.0.1:8030`)로 가는 연결과 Docker 소켓을 막을 수 있고, 그러면 `./ft next`·`./ft list` 같은 명령이 서버에
닿지 못합니다. 이때 `./ft`는 "서버가 꺼져 있어요"라고 하지 않고 막은 쪽을 말한 뒤, `다음:` 줄에 허용 방법을 적습니다.

```text
Codex 샌드박스가 이 컴퓨터의 서버(http://127.0.0.1:8030)로 가는 연결을 막았어요(Operation not permitted).
다음: ./ft 가 이 컴퓨터의 서버에 닿게 허용한 뒤 다시 실행해 주세요.
  - Codex: ~/.codex/config.toml 에 [sandbox_workspace_write] network_access = true 를 넣고 …
```

`./ft doctor`의 마지막 `샌드박스` 줄은 지금 샌드박스 안인지와 무엇이 막혔는지(서버 연결, Docker 소켓)를 보여 줍니다.
샌드박스는 에이전트가 명령에 붙이는 환경 변수로 알아보고(`CODEX_SANDBOX`, `CODEX_SANDBOX_NETWORK_DISABLED`는 Codex,
`SANDBOX_RUNTIME`은 Claude Code의 샌드박스), 그런 변수가 없어도 연결이 `EPERM`(Operation not permitted)으로 막히면
샌드박스(또는 방화벽)로 봅니다.

서버 켜기·끄기(`./ft up`, `server`, `down`, `logs`, `update`)는 Docker 소켓을 쓰므로 선생님 터미널에서 실행하는 것이
가장 간단합니다. 에이전트 안에서는 `./ft next`·`answer`와 해설지 명령만 서버에 닿으면 됩니다. 이 명령들이 쓰는 파일은
기본으로 저장소 안 `.forteachers/`에 있어서, 작업 폴더에 쓸 수 있는 샌드박스(Codex `workspace-write`, Claude Code 기본값)면
충분합니다(`export -o`, `page ID 쪽 파일`, `--log`로 다른 곳을 정하면 그곳에도 쓸 수 있어야 합니다). 서버의 연결 정보
`data/agent-token`(또는 `FORTEACHERS_DATA_PATH`의 것)은 읽을 수 있어야 합니다. 샌드박스가 그 읽기를 막으면
`연결 정보 파일(…)을 읽지 못했어요`가 나오고, 읽기를 허용하거나 `FORTEACHERS_TOKEN`에 값을 넘기면 됩니다.

### Codex

Codex CLI의 기본 샌드박스(`workspace-write`)는 명령의 네트워크를 끕니다. 이 컴퓨터의 서버도 네트워크라서 켜야 합니다.

```toml
# ~/.codex/config.toml
[sandbox_workspace_write]
network_access = true
```

이번 실행에만 켜려면 `codex -c 'sandbox_workspace_write.network_access=true'`로 시작합니다. 승인을 묻는 모드
(`on-request`)라면 Codex가 이 명령을 샌드박스 밖에서 실행해도 되는지 물을 때 승인해도 됩니다. `network_proxy` 기능을
켜 두었다면 이 컴퓨터의 주소(loopback)는 따로 허용해야 합니다: `[features.network_proxy]`의 `domains`에
`"127.0.0.1" = "allow"`를 더합니다.

### Claude Code

Claude Code의 샌드박스는 이 컴퓨터의 주소로 가는 연결을 막고(macOS Seatbelt에서는 `EPERM`, Linux에서는 분리된
네트워크 안의 연결 거부), 다른 호스트는 허용한 것만 프록시로 내보냅니다. `./ft`를 샌드박스 밖에서 실행하게 하는 것이 가장
확실합니다(macOS·Linux 모두). 사용자 설정에 넣습니다(관리자가 샌드박스를 강제하면 저장소의 설정은 무시됩니다).

```json
// ~/.claude/settings.json
{
  "sandbox": {
    "excludedCommands": ["./ft *"]
  }
}
```

Claude Code는 명령줄의 글자로 맞춰 보므로 `./ft next`처럼 저장소 루트에서 단독으로 실행해야 맞습니다
(`cd 폴더 && ./ft next`는 샌드박스 안에 남습니다). 제외된 명령도 평소의 권한 확인은 거칩니다. macOS에서 서버 주소만
열려면 `"network": {"allowLocalBinding": true}`도 됩니다. Docker 소켓을 `allowUnixSockets`로 여는 방법도 있지만,
Docker 소켓은 컴퓨터 전체에 닿는 통로라서 권하지 않습니다.

근거 문서: Codex [Agent approvals & security](https://developers.openai.com/codex/agent-approvals-security)(네트워크
허용, `network_proxy`의 loopback 규칙)·[Sandbox](https://developers.openai.com/codex/sandboxing), 환경 변수는
[codex-rs/core/src/spawn.rs](https://github.com/openai/codex/blob/main/codex-rs/core/src/spawn.rs). Claude Code
[Sandboxing](https://code.claude.com/docs/en/sandboxing)(`excludedCommands`, 샌드박스 밖 재시도)·[Settings](https://code.claude.com/docs/en/settings-reference)
(`allowLocalBinding`, `allowUnixSockets`)·[환경 변수](https://code.claude.com/docs/en/env-vars)(`CLAUDECODE`),
`SANDBOX_RUNTIME`은 Claude Code가 쓰는 [sandbox-runtime](https://github.com/anthropics/sandbox-runtime)이 붙입니다.

## 문제 해결

`./ft`의 실패(서버·Docker·파일·연결 정보에 닿지 못했을 때, 서버가 요청을 받지 않았을 때, 명령을 잘못 썼을 때)는 원인
한 줄과 `다음:` 한 줄로 나옵니다. 에이전트가 읽어 온 두 문장은 예전 한 줄 그대로입니다: `./ft next`의 "기다리는 요청이
없어요"(종료 코드 3)와 `./ft answer`의 "서버가 이 답을 받지 않았어요"(4). 터미널에서는 표시(✓ ✗ !)와 색이 붙고,
파이프나 파일로 가면(에이전트가 읽을 때) 같은 줄이 색 없이 나갑니다. `NO_COLOR=1`이면 색을 끄고, `FORCE_COLOR=1`이면
파이프에서도 켭니다(`FORCE_COLOR=0`·`false`는 끔).

| 첫 줄 | 원인 | 할 일 |
|---|---|---|
| `서버가 꺼져 있어요(… 에서 연결을 받지 않아요)` | 서버가 꺼져 있음 | `./ft server`(또는 `./ft up`) |
| `… 샌드박스가 이 컴퓨터의 서버(…)로 가는 연결을 막았어요` | 에이전트 샌드박스가 연결을 막음(`EPERM`) | 위 "에이전트 샌드박스 안에서"의 허용 설정 |
| `서버(…)에 닿지 못했어요. 서버가 꺼져 있거나, … 샌드박스가 막고 있어요` | 샌드박스 안에서 연결 거부(Linux의 분리된 네트워크) | 선생님 터미널에서 `./ft doctor`, 켜져 있으면 허용 설정 |
| `… 프록시가 이 컴퓨터의 서버(…)를 막았어요(HTTP 403)` | `FORTEACHERS_URL`이 프록시를 거치는 주소일 때 그 프록시가 막음(기본 주소 `127.0.0.1`은 프록시를 거치지 않음) | 프록시 설정에서 그 주소 허용, 또는 `./ft`를 샌드박스 밖에서 |
| `프록시(…)가 연결을 받지 않아 서버(…)에 닿지 못했어요` | `HTTP_PROXY`가 꺼진 프록시를 가리킴 | 프록시를 켜거나 `NO_PROXY=127.0.0.1,localhost` |
| `서버가 요청에 오류(HTTP N)로 답했어요(…)` | 서버(또는 그 주소의 다른 프로그램)가 오류로 답함 | `./ft logs` |
| `서버가 받지 않았어요: … (N)` | 서버가 그 요청을 거절함(뒤의 문장이 서버의 이유) | `다음:` 줄은 서버가 보낸 오류 코드로 고릅니다: 없는 해설지는 `./ft list`, 다른 곳에서 먼저 저장했으면 `./ft open`으로 새 판, 승인한 문항이 없으면 확인 뒤 `./ft save ID --approve`(선생님이 정함), 해설 대상이 없으면 `./ft make ID --audience 대상`, 그 밖에는 서버의 문장대로 |
| `'…'에 맞는 해설지가 없어요` · `… 여럿이에요` | ID나 제목이 틀림(이 컴퓨터에서 찾은 결과) | `./ft list`의 ID(앞 8글자)나 제목 |
| `서버가 제시간에 답하지 않았어요` · `응답 도중 연결을 끊었어요` | 서버가 바쁘거나 막 켜지는 중 | 잠시 뒤 다시, 계속되면 `./ft logs` |
| `서버 주소의 이름(…)을 찾지 못했어요` | `FORTEACHERS_URL`이 틀림 | 주소 확인(기본 `http://127.0.0.1:8030`) |
| `서버의 연결 정보(data/agent-token)를 찾지 못했어요` | 서버를 아직 한 번도 켜지 않음 | `./ft server` |
| `연결 정보 파일(…)을 읽지 못했어요` | 파일 권한이나 샌드박스가 `data/` 읽기를 막음 | 권한 확인, 샌드박스 읽기 허용 |
| `서버가 연결 정보(agent-token)를 받지 않았어요(401)` | 다른 데이터 폴더의 토큰 | `FORTEACHERS_TOKEN`을 지우거나 `FORTEACHERS_DATA_PATH` 맞추기 |
| `Docker가 꺼져 있어요` · `Docker가 없어요` | Docker Desktop·OrbStack이 꺼짐 또는 없음 | 켜거나 설치 |
| `… 샌드박스가 Docker 소켓(…) 연결을 막았어요` | 에이전트 샌드박스가 Docker 소켓을 막음 | 서버 켜기·끄기는 선생님 터미널에서 |
| `Docker 소켓(…)을 쓸 권한이 없어요` | Linux에서 `docker` 그룹이 아님 | `sudo usermod -aG docker $USER` 뒤 다시 로그인 |
| `서버를 켜지 못했어요(이유는 위 Docker 메시지예요)` | `docker compose up`이 실패함(흔히 포트를 다른 프로그램이 씀) | `FORTEACHERS_PORT=8031 ./ft up`, 아니면 `./ft logs` |
| `서버가 90초 안에 켜지지 않았어요` | 컨테이너는 떴지만 서버가 답하지 않음 | `./ft logs` |
| `새 버전을 받지 못했어요(…)` | `./ft update`의 `git pull --ff-only`가 실패함(고친 파일, 갈라진 기록). v0.3.0 전에 받은 폴더는 저장소 기록을 다시 써서 늘 갈라짐 | 고친 파일이면 `git status`로 확인해 커밋하거나 옮기고 다시. v0.3.0 전에 받은 폴더면 한 번만 `git fetch origin && git reset --hard origin/main` 뒤 다시, 또는 새로 clone(`data/`·`.forteachers/`는 남고, 저장소 파일을 고친 내용은 사라짐) |
| `파일이 없어요(…)` | 경로가 틀림 | 경로 확인(`ls`) |
| `파일을 쓰거나 읽지 못했어요(…)` · `디스크 공간이 모자라…` | 읽기 전용 샌드박스, 권한, 디스크 | 작업 폴더 쓰기 허용(Codex `--sandbox workspace-write`), 권한, `df -h` |
| `… 파일(…)이 JSON이 아니에요(N번째 줄 M번째 글자)` | `./ft answer`·`save`에 준 파일의 JSON이 깨짐 | 그 줄을 고치고 다시 |
| `빠진 값이 있어요: …` · `… 에는 숫자를 써요` | 명령의 값을 잘못 씀 | 함께 나온 `쓰는 법:`과 `./ft 명령 -h` |
| `모르는 명령이에요: …` · `모르는 옵션이에요: …` | 없는 명령이나 옵션 | `다음:`의 가까운 명령, `./ft help` |

종료 코드:

| 코드 | 언제 |
|---|---|
| 0 | 됐어요 |
| 1 | 서버·Docker·파일·연결 정보에 닿지 못함, 서버가 요청을 받지 않음, `./ft job`의 작업이 실패함, `./ft doctor`에서 Docker·서버·연결 정보 가운데 하나라도 안 됨 |
| 2 | 명령을 잘못 씀(빠진 값, 모르는 명령·옵션), `./ft answer`·`save`에 준 파일을 읽지 못함, `./ft make`에 없는 문항 번호 |
| 3 | `./ft next`가 기다린 요청이 없음 |
| 4 | 서버가 `./ft answer`의 답을 받지 않음(요청이 이미 끝났거나 넘어감) |
| 5 | 선생님이 정할 일이라 멈춤: `./ft save`가 새 승인을 `--approve` 없이 받음, `./ft delete`에 `--yes`가 없음 |

## 명령

| 명령 | 하는 일 |
|---|---|
| `./ft up` | 서버를 켜고 대시보드를 연 뒤 작업자 실행(`claude`나 `codex`가 있을 때). 뒤에 작업자 옵션을 붙일 수 있음 |
| `./ft server` | 서버만 켬 |
| `./ft worker [--backend claude\|codex] [--model 이름] [--parallel N]` | 작업자만 실행. 기본은 `claude`가 있으면 claude, 없으면 codex, 동시에 2개 |
| `./ft down` | 서버 끄기(데이터는 `./data`에 남음) |
| `./ft logs` · `./ft doctor` | 서버 로그 보기 · Docker, 서버, 연결 정보, CLI, 에이전트 샌드박스 점검(막혔으면 다음 할 일까지) |
| `./ft update` | 새 버전 받기(`git pull` 후 이미지 갱신) |
| `./ft report` · `./ft usage` | 단계·문항별 사용량 · 지금 구독 사용률(모델 호출 없음) |
| `./ft next [--wait 초] [--worker 이름]` / `./ft answer <요청ID> <파일> [--worker 이름]` | 에이전트용: 요청 하나를 파일로 받기 / 답 보내기(받을 때 쓴 `--worker`를 그대로). 보낸 요청과 답은 `.forteachers/requests/answered/<요청ID>/`에 최근 300개까지 남고, 서버가 판정을 알려 주면 통과·반려를 바로 출력 |
| `./ft list` · `new` · `open` · `save` · `read` · `make` · `job` · `page` · `export` · `versions` · `restore` · `delete` | 에이전트용: 대시보드에서 하는 일을 셸에서(`agent/desk.py`). `./ft help`에 묶음별 설명, 명령마다 `./ft 명령 -h`. `make`의 `--audience`는 `m1s1`·`m1s2`·`m1`(중1 전체)부터 `h2`까지와 `h3`(고3·수능) |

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
| `NO_COLOR`, `FORCE_COLOR` | 없음 | `./ft` 출력의 색 끄기 / 파이프에서도 켜기(`FORCE_COLOR=0`·`false`는 끔). 색은 원래 터미널에서만 씁니다 |

`CODEX_SANDBOX`, `CODEX_SANDBOX_NETWORK_DISABLED`, `SANDBOX_RUNTIME`, `CLAUDECODE`는 에이전트가 정하는 값이고, `./ft`는
샌드박스를 알아보려고 읽기만 합니다("에이전트 샌드박스 안에서").

### 서버(`server/config.py`)가 읽는 것

`compose.yaml`은 이 가운데 `FORTEACHERS_AGENT_WAIT`, `FORTEACHERS_API_MONTHLY_MICRO_USD`, `FORTEACHERS_PREPARE`,
`FORTEACHERS_PROBLEM_WORKERS`만 셸에서 컨테이너로 넘깁니다. 나머지를 Docker에서 바꾸려면 `compose.yaml`의
`environment`에 줄을 더하세요. Docker 없이 실행하면 셸 환경 변수 그대로입니다.

| 환경 변수 | 기본값 | 설명 |
|---|---|---|
| `FORTEACHERS_AGENT_WAIT` | 600 | 요청을 가져갈 에이전트를 기다리는 시간(초) |
| `FORTEACHERS_AGENT_VERDICT_WAIT` | 3 | 답을 받은 뒤 검사 결과(통과·반려)를 응답에 담으려고 기다리는 시간(초, 0~10) |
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
| `agent/` | 선생님 쪽 작업자(`worker.py`), 셸 명령(`desk.py`), 닿지 못한 원인과 `./ft doctor`(`reach.py`), 터미널 출력(`term.py`). 표준 라이브러리만 씀 |
| `skills/forteachers/SKILL.md`, `AGENTS.md` | 에이전트가 직접 답할 때 따르는 지침 |
| `src/` | 대시보드(React 18 + Vite, TypeScript) |
| `server/` | Python 3.12 이상 서버(표준 라이브러리 HTTP + SQLite): 해설지, 작업(`jobs.py`), 생성 연결(`harness.py`), 편집 재검산, 내보내기(PDF·Word·HWPX), 스타일 |
| `engine/` | 생성 엔진: 단계, CAS 검산, 교육과정·방법 목록, 그림 장면, 에이전트 대기열(`agent_provider.py`) |
| `experiments/` | 실제 모델 평가 도구(`live_eval/`), 검수용 골든셋(`golden/`), 시제품 |
| `e2e/` | 유즈케이스 E2E(`docs/product/USE_CASES.md` 기준) |
| `scripts/` | `verify.sh`(단일 검증), `e2e.sh`, `offline_server.py`, 모델 없는 스모크 |
| `docs/` | 구조, 결정 기록(ADR), 제품 명세, 실측 보고서 |
