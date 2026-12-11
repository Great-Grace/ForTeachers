# 기여 안내

고치기 전에 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)를 한 번 읽어 주세요. 결정의 이유는 `docs/adr/`에 있습니다.

## 개발 환경

### Docker로 (사용자와 같은 길)

```bash
FT_BUILD=1 ./ft up        # 지금 소스로 이미지를 빌드해 켜고 작업자를 실행
./ft logs                 # 서버 로그
./ft down
```

`Dockerfile`이나 문서 도구 판본을 바꿨다면 이 길로 확인합니다.

### Docker 없이 (화면·서버를 고칠 때)

필요한 것: pnpm, uv, Python 3.12 이상. 수식 내보내기에는 pandoc 3.9 이상, 한글·Word 올리기에는 LibreOffice가
호스트에 있어야 합니다(없으면 그 기능만 안 됩니다).

```bash
pnpm install
uv sync --project server
uv run --project server python -m server      # API 서버, 127.0.0.1:8000, 데이터는 server/data
pnpm dev                                      # 다른 터미널: vite, http://127.0.0.1:1420 (/api는 8000으로 프록시)
```

모델 작업까지 돌리려면 작업자를 이 서버에 붙입니다(본인 구독을 씁니다).

```bash
FORTEACHERS_URL=http://127.0.0.1:8000 FORTEACHERS_DATA_PATH=server/data python3 agent/worker.py run
```

`FORTEACHERS_DATA_PATH`를 주는 이유: 작업자는 토큰을 `./data`에서 먼저 찾으므로, Docker로 한 번 켠 적이 있으면
그쪽 토큰을 읽습니다. `package.json`의 `server:dev`·`worker:dev`가 위 두 명령입니다.

모델 없이 화면 전체를 보려면 오프라인 서버를 씁니다(실제 앱 + 결정적 가짜 생성기).

```bash
./node_modules/.bin/vite build
server/.venv/bin/python scripts/offline_server.py <빈 데이터 폴더> 8020     # http://127.0.0.1:8020
```

## 검증

```bash
bash scripts/verify.sh              # ruff(server·experiments·agent), tsc, biome, vitest, vite build, 서버·엔진 unittest. 마지막 줄 ALL CHECKS PASSED
bash scripts/e2e.sh                 # 유즈케이스 E2E(설치된 Chrome, 모델 호출 없음)
bash scripts/e2e.sh --only UC-F     # 묶음 하나
```

모델 없이 프로그램 전체(서버 → 대기열 → 작업자 → 검사 → PDF)를 확인하는 스모크도 있습니다. 녹화된 답으로 답하는
`replay` 백엔드를 씁니다.

```bash
# 켜져 있는 서버에: 공개 문항 두 개를 넣고, 초안을 기다리고, 승인하고, PDF를 받음. 끝에 SMOKE PASSED
python3 agent/worker.py run --backend replay        # 다른 터미널(FORTEACHERS_URL로 서버 지정)
python3 scripts/smoke_client.py http://127.0.0.1:8030

# 이미지 빌드부터: 8039 포트로 서버를 켜고 replay 작업자와 위 스모크를 돌린 뒤 끔(디스크 약 6GB 필요)
bash scripts/docker_smoke.sh
```

`v*` 태그를 올리면 `.github/workflows/image.yml`이 이미지(amd64·arm64)를 ghcr.io에 게시하고, `./ft up`이 그것을
받습니다. 판을 내는 순서(판 번호, CHANGELOG, 태그, 릴리스 노트)는 [docs/RELEASING.md](docs/RELEASING.md)에 있습니다.

- PR은 `verify.sh` 통과가 조건입니다. 화면을 바꿨으면 `e2e.sh`도 돌리고, 유즈케이스가 바뀌면
  `docs/product/USE_CASES.md`를 함께 고칩니다. PR 본문은 [템플릿](.github/PULL_REQUEST_TEMPLATE.md)을 따르고, 사용자에게
  보이는 변경이면 `CHANGELOG.md` 맨 위의 `## 다음 판`에 한 항목을 더합니다(그 절이 없으면 맨 위에 새로 엽니다). 이슈는
  양식(문제 알리기, 제안, 질문)으로 받습니다.
- `./ft` 출력을 바꿀 때: 실패는 원인 한 줄과 `다음:` 한 줄로 쓰고(`agent/reach.py`의 `Problem`과 `report`), 색·표시·표는
  터미널에서만 붙입니다(`agent/term.py`). 파이프로 나가는 글은 에이전트가 읽으므로 모양을 바꾸지 않습니다. `./ft next`의
  JSON과 `answer`·`open`·`save`가 성공할 때의 출력은 에이전트가 읽는 약속이라 그대로 둡니다. 종료 코드의 뜻은
  [SETUP의 문제 해결](docs/SETUP.md#문제-해결)에 있습니다. 테스트는 `server/tests/test_agent_*.py`에 있습니다.
- 두 스크립트는 모델을 부르지 않습니다. 실제 모델로 재는 도구는 `experiments/live_eval/`에 있고, 자기 구독이나
  키를 쓰므로 PR의 조건이 아닙니다.

## 어디에 무엇이 있나

| 경로 | 내용 |
|---|---|
| `src/` | 대시보드(React + TypeScript). 서버 계약 `client.ts`, `harness-contracts.ts` |
| `server/` | 서버. 경로표 `routes.py`, 작업 `jobs.py`, 생성 연결 `harness.py`, 실패 사유 `reasons.py`, 내보내기 `*_export.py` |
| `engine/` | 생성 엔진과 에이전트 대기열(`agent_provider.py`) |
| `agent/worker.py` | 호스트 작업자(`./ft up`·`worker`·`next`·`answer`) |
| `agent/desk.py` | 해설지 명령(`./ft list`·`new`·`open`·`save`·`export` …) |
| `agent/reach.py` | 서버·Docker에 닿지 못한 원인(꺼짐, 에이전트 샌드박스, 권한)과 다음 할 일, `./ft doctor` |
| `agent/term.py` | 터미널 출력(색, ✓/✗ 표시, 표)과 한국어 인자 오류. 파이프로 나갈 때는 그대로의 글 |
| `scripts/` | `verify.sh`, `e2e.sh`, `offline_server.py`, 스모크(`smoke_client.py`, `docker_smoke.sh`) |
| `engine/cli_providers.py` | 평가 도구용 공급자(`experiments/`에서만 씀, 제품 경로가 아님) |
| `skills/forteachers/SKILL.md` | 에이전트가 직접 답할 때의 지침 |
| `e2e/` | 유즈케이스 E2E(`run.mjs`, `lib/`, `uc/`) |
| `docs/` | 문서. 새 문서는 `docs/README.md`의 구조에 맞춰 넣고 색인에 추가 |

## 저장소에 넣지 않는 것

- **남의 문제.** 시험지·교재·문제집의 문항과 해설은 원문도, 바꿔 쓴 것도, 스캔도 넣지 않습니다. 코드, 테스트,
  픽스처, 문서, 커밋 메시지, 이슈 모두 해당합니다. 테스트와 예제에는 직접 만든 문항만 씁니다.
- **개인 데이터.** `data/`, `server/data/`, `.env*`, 선생님의 문제지와 해설지, `agent-token`.
- 비공개 문항으로 잰 결과를 적어야 하면 집계 수치만 적고, 세트를 가리키는 경로나 문항 내용은 적지 않습니다.
- 실제 인프라의 주소·계정·키, 개인 이메일.

## 에이전트 백엔드 더하기

`agent/worker.py`의 백엔드는 요청 하나를 답 하나로 바꾸는 클래스입니다. `Claude`와 `Codex`가 예입니다.

```python
class MyAgent:
    name = "myagent"                      # /api/agent/next 의 backend 값, 대시보드 표시에 쓰임

    def __init__(self, model: str | None, timeout: float): ...

    def answer(self, request: dict, image: tuple[bytes, str] | None) -> dict:
        # request: id, stage, instructions, input, schema, image, hint (docs/ARCHITECTURE.md 3절)
        # image: (바이트, MIME) 또는 None
        return {"output": {...}, "model": "쓴 모델 이름", "usage": {...}}   # usage는 선택
```

- 답을 만들지 못하면 `WorkerError(code, message)`를 던집니다. `code`는 `quota`, `network`, `timeout`,
  `incomplete`, `unsupported`, `output_limit` 가운데 하나입니다. 구독 한도는 꼭 `quota`로 알려야 작업이 그
  이유로 멈춥니다.
- `output`은 `request["schema"]`에 맞는 JSON 객체 하나여야 합니다. 서버가 다시 검사하므로 작업자에서 고쳐
  쓰지 않습니다.
- CLI는 빈 임시 폴더에서, 도구와 프로젝트 설정 없이 실행합니다(문항 글이 지시문과 함께 들어갑니다).
- `backend()`에 이름을 더하고 `--backend`의 `choices`에 넣습니다. 표준 라이브러리만 씁니다(사용자 컴퓨터에
  아무것도 설치하지 않기 위해서입니다).

## 커밋

제목은 영어 한 문장으로, 무엇을 고쳤는지가 아니라 고친 뒤의 동작을 씁니다. 필요하면 `Fix:`, `Guard:` 같은 머리말을
붙입니다. 저장소의 예:

```
Fix: a system of equations no longer fails the whole PDF
Guard: a solution that never uses a given condition is re-read, then sent to the teacher
Read every condition of a figure problem, and read it again when it fails
```

## 라이선스

기여한 내용은 저장소의 [LICENSE](LICENSE)(Apache-2.0 + Commons Clause)로 배포됩니다.

## 행동 강령

이 프로젝트에 참여하는 모든 사람은 [행동 강령](CODE_OF_CONDUCT.md)을 지킵니다. 질문과 도움은 [SUPPORT](SUPPORT.md)를
봐 주세요.
