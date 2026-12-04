# ForTeachers

- 검증은 `bash scripts/verify.sh` 하나로 한다(`pnpm <script>`는 프롬프트로 멈출 수 있음). 통과 증거 없이 완료를 보고하지 않는다.
- 실제 모델을 부르는 확인(`./ft worker`, `experiments/live_eval/`, `test_live_*.py`)은 관리자 본인의 구독을 쓴다. 실행마다 사용자 승인을 받는다.
- `.env*`와 `data/`, `server/data/`는 읽지 않는다. 남의 시험지·교재 문항은 저장소에 넣지 않는다.
- 구조는 `docs/ARCHITECTURE.md`, 문서는 `docs/README.md`의 구조를 따른다. 세션 기록은 `.harness/`에 둔다(git 제외).
