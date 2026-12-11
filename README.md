<div align="center">

<h1>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.png" />
  <img src="docs/assets/banner-light.png" alt="ForTeachers" width="100%" />
</picture>
</h1>

**수학 문제지를 올리면, 검산을 통과한 해설지 초안이 나옵니다.**<br/>
선생님 컴퓨터에서 돌고, 해설은 선생님이 이미 쓰는 AI 구독(Claude Code, Codex 등)이 씁니다.

[![최신 릴리스](https://img.shields.io/github/v/release/Great-Grace/ForTeachers?color=23302A&label=release)](https://github.com/Great-Grace/ForTeachers/releases/latest)
[![verify 워크플로 상태](https://img.shields.io/github/actions/workflow/status/Great-Grace/ForTeachers/verify.yml?branch=main&label=verify)](https://github.com/Great-Grace/ForTeachers/actions/workflows/verify.yml)
[![라이선스: Apache 2.0 + Commons Clause](https://img.shields.io/badge/license-Apache_2.0_%2B_Commons_Clause-23302A)](LICENSE)
[![컨테이너 이미지 빌드 상태: ghcr.io/great-grace/forteachers](https://img.shields.io/github/actions/workflow/status/Great-Grace/ForTeachers/image.yml?label=ghcr.io%20image&logo=docker&logoColor=white)](https://github.com/Great-Grace/ForTeachers/pkgs/container/forteachers)
![플랫폼: macOS, Linux](https://img.shields.io/badge/platform-macOS_%7C_Linux-lightgrey)

[빠른 시작](#-빠른-시작) · [어떻게 확인하나](#-어떻게-확인하나) · [실측](#-실측) · [설치와 설정](docs/SETUP.md) · [변경 기록](CHANGELOG.md)

<img src="docs/assets/demo.gif" alt="예제 문제지로 본 전체 흐름: 예제 문제지로 시작해 문항 4개를 확인하고, 학년과 양식을 고른 뒤, 만들어진 해설과 그래프를 읽고 문항마다 승인해서 PDF로 내려받는다" width="100%" />

<sub>예제 문제지로 본 흐름: 시작 → 문항 확인 → 학년·양식 → 해설 검토·승인 → 내려받기. 에이전트의 답(문항 읽기, 풀이, 해설 문장,
그림 설정)은 화면을 보여 주려고 미리 써 둔 것이고, 상태 줄의 "에이전트 2개 연결됨"은 그 답을 서버에 보내는 replay 작업자
(<code>./ft worker --backend replay</code>)입니다. 검산됨·교차 확인됨 표시와 그래프는 서버가 그 답을 실제로 검산하고 그린 결과입니다.
실제로는 선생님의 에이전트가 해설을 쓰는 동안 문항마다 시간이 걸립니다.</sub>

</div>

## ✨ 무엇을 하나

- 📄 **어떤 문제지든:** PDF(글자 있는 것·스캔), 사진, 한글(HWP·HWPX), Word를 올리면 문항과 그림을 나눠 읽습니다.
- ✅ **검산을 통과한 풀이만:** 모델의 말을 믿지 않습니다. CAS(sympy) 검산과, 풀이를 보지 않고 따로 구한 독립 풀이가
  맞아야 해설이 됩니다.
- 🎓 **학년에 맞게:** 2022 개정 교육과정의 학년·학기를 고르면 그보다 높은 개념을 쓴 풀이는 거부합니다.
- 📈 **그림은 코드가:** 함수 그래프와 작도는 검증된 식에서 코드가 정확한 좌표로 그립니다.
- ✍️ **마지막 결정은 선생님이:** 고치면 다시 검산하고, 승인한 문항만 PDF·Word·한글(HWPX)로 내보냅니다. 고친 기록에서
  선생님의 문체를 배워 제안합니다.
- 🏠 **내 컴퓨터에서:** 계정도, 로그인도, 우리 쪽 서버도 없습니다. 자료는 이 폴더의 `./data`에만 있습니다.

## 🚀 빠른 시작

[Docker](https://www.docker.com/products/docker-desktop/)와 로그인된 [Claude Code](https://claude.com/claude-code)
또는 [Codex](https://github.com/openai/codex) CLI가 있으면 됩니다.

```bash
git clone https://github.com/Great-Grace/ForTeachers.git
cd ForTeachers
./ft up
```

브라우저에서 `http://localhost:8030`이 열립니다. 문제지를 올리고(파일이 없으면 **예제 문제지로 해 볼게요**)
**해설 만들기**를 누르세요. 멈출 때는 `Ctrl-C`, 서버까지 끄려면 `./ft down`입니다.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/home-dark.png" />
  <img src="docs/assets/home-light.png" alt="ForTeachers 첫 화면: 문제지를 올리거나 예제 문제지로 시작하고, 문항 확인·학년과 양식·검토와 승인·내려받기 네 단계로 해설지를 만든다" width="100%" />
</picture>

> [!TIP]
> Antigravity처럼 다른 에이전트를 쓰거나, 내 API 키로 돌리거나, 포트·동시 실행 수를 바꾸려면
> [설치와 설정](docs/SETUP.md)을 보세요. 막히면 `./ft doctor`가 원인과 다음 할 일을 알려 줍니다. Codex·Claude Code
> 샌드박스 안에서 `./ft`가 서버에 닿지 못하면 [에이전트 샌드박스 안에서](docs/SETUP.md#에이전트-샌드박스-안에서)를 보세요.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/confirm-dark.png" />
  <img src="docs/assets/confirm-light.png" alt="문항 확인 화면: 나눈 문항을 카드로 보여 주고 하나씩 확인 완료로 표시한다" width="100%" />
</picture>

## 🔍 어떻게 확인하나

서버는 일을 **단계 요청**으로 나눠 대기열에 올리고, 선생님의 에이전트가 하나씩 답합니다. 누가 답했든 서버가 형식과
수학을 검사하고, 틀린 답은 이유를 붙여 그 단계에 다시 냅니다.

```mermaid
flowchart LR
    A["📄 문제지"] --> B["읽기<br/>문항 · 그림"]
    B --> C["👀 선생님<br/>문항 확인"]
    C --> D["풀이<br/>탐색 + 독립 풀이"]
    D --> E{"검산<br/>sympy · 답 대조"}
    E -- 반려 --> D
    E -- 통과 --> F["해설 · 그림"]
    F --> G["✍️ 선생님<br/>수정 · 승인"]
    G --> H["📑 PDF · Word · 한글"]
```

- **정답:** 자동 검증되거나 독립 풀이와 일치한 풀이만 해설로 내고, 문항마다 검증 수준을 표시합니다. 검증하지 못하면
  해설 대신 이유와 다음 할 일을 보여 줍니다.
- **해설 문장:** 수식은 닫힌 관계식이 참인지, 문장은 분량·말투·단계 대응을 검사합니다.
- **승인:** 그림에서 읽은 조건과 증명의 단계별 항목은 선생님이 확인해야 승인됩니다. 고치면 승인이 풀리고 다시 검산합니다.

모델은 컨테이너 밖에서 돕니다. 작업자(`./ft up`)가 요청마다 `claude -p`나 `codex exec`를 빈 폴더에서 한 번 실행하거나,
셸을 쓰는 에이전트가 [스킬](skills/forteachers/SKILL.md)을 따라 `./ft next`·`./ft answer`로 직접 답합니다.
자세한 흐름은 [ARCHITECTURE](docs/ARCHITECTURE.md)에 있습니다.

## 📊 실측

2026-12-08, Claude Code 작업자(Sonnet·Haiku, 동시 4개)로 실제 수능 수학 원본 PDF를 처음부터 끝까지 돌렸습니다.

| 시험 | 쪽 읽기 | 그림 찾기 | 해설 초안 | 정답표 일치 |
|---|:---:|:---:|:---:|:---:|
| 2027학년도 수능 | 46/46 | 8/8 | 46/46 | **46/46** |
| 2026학년도 수능 | 46/46 | 8/8 | 44/46 | **44/44** |

한 해에 약 280회 호출, 30~40분이 걸렸습니다. 2026의 초안 2개가 빠진 원인은 검사 코드의 버그였고 고쳤습니다(실제
모델로는 다시 재지 않음).

## ⚠️ 알아 둘 것

- **해설의 질은 에이전트에 따라 다릅니다.** 검사는 오답을 막지만 문장과 통과율은 답한 AI에 따라 달라집니다. 실제
  구독으로 확인한 것은 Claude Code뿐입니다.
- **읽은 결과는 원문과 비교해 확인해 주세요.** 손글씨 판독 정확도는 재지 않았습니다.
- **입체 도형과 일부 보조선 그림은 아직 못 그립니다**([FIGURE_THEME_EVAL](docs/reports/FIGURE_THEME_EVAL.md)).
- **긴 문제지는 구독 한도를 빨리 씁니다.** 한도에 닿으면 멈추고, 풀린 뒤 남은 문항을 다시 만들면 됩니다.
- **문항 글과 쪽 이미지는 답하는 AI로 갑니다.** 그 구독의 데이터 정책이 적용되니 학생 이름 같은 개인정보는 가리고
  올려 주세요. 이 프로그램 자체는 사용 기록을 어디에도 보내지 않습니다.

## 📚 문서

| 문서 | 내용 |
|---|---|
| [설치와 설정](docs/SETUP.md) | 에이전트별 연결, 에이전트 샌드박스, 문제 해결, 명령 전체, API 키 모드, 환경 변수, 저장소 구조 |
| [ARCHITECTURE](docs/ARCHITECTURE.md) | 구성 요소, 문항이 초안이 되는 흐름, 신뢰 경계 |
| [ADR-015](docs/adr/015-local-agent-driven.md) | 로컬 + 선생님의 에이전트 구조로 바꾼 이유 |
| [CONTRIBUTING](CONTRIBUTING.md) | 개발 환경과 검증(`bash scripts/verify.sh`), [행동 강령](CODE_OF_CONDUCT.md) |
| [도움 받기](SUPPORT.md) | 질문·문제·제안을 어디로 보내는지, 올리지 말아야 할 것, 지원하는 판 |
| [보안](SECURITY.md) | 보안 문제를 비공개로 알리는 방법과 범위 |
| [문서 색인](docs/README.md) | 결정 기록, 제품 명세, 실측 보고서 전체 |

버그·제안·질문은 [이슈](https://github.com/Great-Grace/ForTeachers/issues/new/choose)로 알려 주세요. 재현할 때는 직접 만든 문항을
써 주시고, 시험지·교재 문항이나 학생 이름이 보이는 화면은 올리지 마세요. 보안 문제는 [SECURITY.md](SECURITY.md)대로
비공개로 알려 주세요.

## 📄 라이선스

[Apache License 2.0 + Commons Clause](LICENSE). 누구나 쓰고, 고치고, 나눌 수 있고, 학원·학교·과외처럼 돈을 받는 수업에
써도 됩니다. 다만 이 소프트웨어 자체나, 가치가 주로 이 소프트웨어에서 나오는 제품·호스팅 서비스를 팔 수는 없습니다.
그래서 OSI 기준의 오픈 소스가 아니라 소스 공개(source-available) 소프트웨어입니다. 글꼴은 SIL Open Font License,
그 밖의 제3자 구성 요소는 [NOTICE](NOTICE)에 있습니다.
