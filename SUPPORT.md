# 도움 받기

ForTeachers는 한 사람이 틈틈이 관리하는 프로젝트입니다. 답이 늦을 수 있어요.

## 먼저 볼 곳

- 설치와 연결, 오류 메시지별 원인과 할 일: [docs/SETUP.md](docs/SETUP.md), 특히 [문제 해결](docs/SETUP.md#문제-해결)
- `./ft doctor`: 서버, Docker, 작업자 토큰, 에이전트 샌드박스 상태를 한 번에 보여 줍니다.
- 구조와 동작: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), 문서 전체 목록: [docs/README.md](docs/README.md)

## 물어보거나 알리기

| 무엇 | 어디로 |
|---|---|
| 설치·연결·쓰는 법이 궁금함 | [이슈: 질문](https://github.com/Great-Grace/ForTeachers/issues/new?template=question.yml) |
| 프로그램이 이상하게 움직임 | [이슈: 문제 알리기](https://github.com/Great-Grace/ForTeachers/issues/new?template=bug.yml) |
| 있었으면 하는 기능 | [이슈: 제안](https://github.com/Great-Grace/ForTeachers/issues/new?template=idea.yml) |
| 보안 문제 | 공개 이슈 말고 [비공개 신고](https://github.com/Great-Grace/ForTeachers/security/advisories/new) ([SECURITY](SECURITY.md)) |
| 행동 강령 위반 | [CODE_OF_CONDUCT](CODE_OF_CONDUCT.md#집행)의 연락 방법 |
| 코드로 고치고 싶음 | [CONTRIBUTING](CONTRIBUTING.md) |

이슈를 올리기 전에 [열린 이슈와 닫힌 이슈](https://github.com/Great-Grace/ForTeachers/issues?q=is%3Aissue)에
같은 문제가 있는지 찾아봐 주세요.

## 올리지 말아 주세요

시험지·교재·문제집의 문항, 학생 이름이나 얼굴이 보이는 화면, `data/` 폴더의 파일, `agent-token`은 이슈에
붙이지 마세요. 문항이 필요하면 직접 만든 문항으로 재현해 주세요.

## 지원하는 판

최신 릴리스만 고칩니다([SECURITY의 지원하는 판](SECURITY.md#지원하는-판)). `./ft update`로 최신 판을 받은 뒤에도
문제가 있으면 알려 주세요.

v0.3.0 전에 받은 폴더에서 `./ft update`가 "새 버전을 받지 못했어요"로 멈추면, 저장소 기록을 다시 썼기 때문입니다. 그
폴더에서 한 번만 `git fetch origin && git reset --hard origin/main`을 실행한 뒤 `./ft update`를 다시 하거나, 새로
clone해 주세요. `data/`와 `.forteachers/`는 그대로 남고, 저장소 파일을 직접 고친 내용은 사라집니다
([변경 기록 v0.3.0](CHANGELOG.md#v030-2026-12-12)).
