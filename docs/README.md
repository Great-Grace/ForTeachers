# docs 색인

처음이면 저장소의 [README](../README.md) → [ARCHITECTURE](ARCHITECTURE.md) → [ADR-015](adr/015-local-agent-driven.md) 순서로 본다.

## 구조
- [SETUP](SETUP.md): 설치와 설정. 에이전트별 연결, 에이전트 샌드박스(Codex, Claude Code) 안에서 쓰기, 문제 해결(오류 첫 줄별 원인과 할 일), 명령 전체, API 키 모드, 환경 변수, 저장소 구조
- [ARCHITECTURE](ARCHITECTURE.md): 구성 요소, 문항 하나가 초안이 되는 흐름, 에이전트 프로토콜, 신뢰 경계, 데이터 폴더
- [HARNESS_CONTRACTS](HARNESS_CONTRACTS.md): 단계 산출물 계약(복원·확인·풀이·검증·해설·승인·내보내기), 스키마 [`harness-contracts.schema.json`](harness-contracts.schema.json)

## adr/ 결정 기록
- [001](adr/001-local-first-macos.md): macOS 우선 결정을 브라우저 앱으로 대체(015로 개정. 옛 Tauri 시제품은 저장소에서 뺐다)
- [002](adr/002-evidence-based-persona.md): 파인튜닝 대신 근거 기반 편집 가능 페르소나
- [003](adr/003-deterministic-math-rendering.md): DiagramSpec과 결정론적 SVG 렌더링
- [004](adr/004-budgeted-model-gateway.md): 예산 강제형 모델 게이트웨이(015로 대체)
- [005](adr/005-open-curriculum-verification.md): 중1~고3 개방형 풀이, 검증 수준, 해설 수식
- [006](adr/006-curriculum-targeted-explanations.md): 2022 개정 교육과정 기준 대상별 해설 밀도, 상위 개념 거부, 대상은 학년·학기
- [007](adr/007-consented-model-improvement.md): 동의한 교사 작업만 모델 개선에 사용(015로 대체)
- [008](adr/008-problem-responsive-harness.md): 문제에 반응하는 하네스(제안): 풀기 전·후 진단, 깊이 3단계, 해설 블록
- [009](adr/009-claude-model-architecture.md): 단계별 Haiku·Sonnet·Opus 배치와 가격표(015에서 배치는 힌트가 됨)
- [010](adr/010-draft-while-checking.md): 확인하는 동안 초안을 미리 만들기, 문항 동시 실행(015에서 기본 꺼짐)
- [012](adr/012-teacher-style-and-feedback.md): 선생님별 해설 스타일과 편집·방법 선택 피드백(015로 개정)
- [014](adr/014-shared-public-solutions-and-credits.md): 공개 시험 문항 풀이 공유와 크레딧(제안, 015로 대체)
- [015](adr/015-local-agent-driven.md): 선생님 컴퓨터에서 돌고 모델 작업은 선생님의 에이전트가 한다
- [016](adr/016-principled-style-verification-labels.md): 문체 학습·길이 관계 검증·학년 허용 목록·탐색 비용·그림 라벨을 원리로 다시 짜기(채택, 2026-12-06)

011(호스팅)과 013(클라우드 배포)은 호스팅 서비스의 운영 기록이라 지웠다.

## product/ 제품 문서
- [PRD](<product/ForTeachers PRD.md>): 제품 원칙과 문제지→해설지 흐름(호스팅 서비스 시절 문서, 머리말 참고)
- [DESIGN](product/DESIGN.md): 화면·접근성·인쇄 디자인 계약과 날짜별 점검 기록(최근: v3.2 마무리, 2026-12-11)
- [유즈케이스 카탈로그](product/USE_CASES.md): 교사 의도 단위 유즈케이스와 화면 규칙, `bash scripts/e2e.sh`의 기준
- [해설 문서 명세](product/EXPLANATION_DOCUMENT_SPEC.md): 블록·양식·판본 구조
- [그림 문항 설계](product/FIGURE_PROBLEMS_SPEC.md): 그림 잡기·사실 확인·그래프 선지·해설 그림
- [조판 명세](product/TYPESETTING_SPEC.md): 해설지 A4 2단 조판 규격(PDF 기준, DOCX·HWPX 대응)
- [해설 품질 루브릭](product/EXPLANATION_RUBRIC.md): 자동 관문, 사람 채점 7항목, 종합 판단

## reports/ 실측 보고서

모두 호스팅 서비스 시절(2026-10~11)에 API나 구독 CLI 경로로 잰 기록이다. 설정 이름은 당시 것이고, 에이전트
경로의 품질 근거가 아니다. 비공개 문항 세트는 집계만 적었고 세트는 배포하지 않는다.

- [OPEN_CURRICULUM_EVAL](reports/OPEN_CURRICULUM_EVAL.md): 중1~고3 공개 95건 실측, 실패 유형과 한계
- [Claude API 모델 배치 실측](reports/CLAUDE_API_ROUTING_EVAL.md): 공개 22문항으로 단계별 모델·노력을 정한 과정과 고친 버그
- [품질 게이트 실측](reports/QUALITY_GATE_RUNS.md), [품질 게이트 판정](reports/QUALITY_GATE.md): 공개 95건과 스캔 흐름 실측, 게이트 기준과 판정
- [대상별 해설 실측](reports/AUDIENCE_LIVE.md): 대상별 밀도 차이, 상위 개념 거부 실패와 조치
- [해설 문체·제목 실측](reports/NARRATION_STYLE_LIVE.md): 문체·제목 규칙 준수
- [양식별 블록 실측](reports/FRAME_BLOCKS_EVAL.md): 10건×3양식의 블록 구조
- [블록 AI 수정 실측](reports/BLOCK_REVISION_LIVE.md): 3건, 고쳐 쓰기 원인
- [개발용 모델 비교](reports/DEV_MODEL_COMPARISON.md): 모델 차이로 고친 하네스 규칙
- [무료 모델 실측](reports/FREE_MODEL_EVAL.md): ADR-008 하네스 첫 측정
- [도형 문항 기준선](reports/FIGURE_THEME_EVAL.md): 직접 쓴 그림 문항 20개, 단계별 그림 전후와 결함
- [그림 위치 찾기 비교](reports/FIGURE_BOXES_EVAL.md): 레이아웃 모델과 읽기 모델의 그림 상자, 정답 위치 기준
- [해설 그림 재설계](reports/FIGURE_STRATEGY.md): 좌표 대신 작도를 받는 안(시제품 `experiments/figure_lab`)
- [리팩토링 중 성능 측정](reports/REFACTOR_PERF.md): 그림 캐시·묶음 컴파일 전후

## 그 밖
- 기여 방법: [CONTRIBUTING](../CONTRIBUTING.md), 행동 강령: [CODE_OF_CONDUCT](../CODE_OF_CONDUCT.md)
- 변경 기록: [CHANGELOG](../CHANGELOG.md), 릴리스 절차: [RELEASING](RELEASING.md)(판 번호, 태그, 이미지 게시, 릴리스 노트)
- 보안 문제 알리기: [SECURITY](../SECURITY.md), 도움 받는 곳: [SUPPORT](../SUPPORT.md), 인용: [CITATION.cff](../CITATION.cff)
- 에이전트가 직접 답하는 방법: [`skills/forteachers/SKILL.md`](../skills/forteachers/SKILL.md), [`AGENTS.md`](../AGENTS.md)
- 실제 모델 평가 도구: [`experiments/live_eval/`](../experiments/live_eval/README.md)(실행마다 승인), 골든셋 [`experiments/golden/`](../experiments/golden/README.md)
