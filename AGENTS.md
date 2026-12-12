# ForTeachers

수학 문제지를 올리면 문항별 해설 초안을 만들고, 선생님이 고쳐서 PDF·한글·Word로 내보내는 로컬 프로그램이에요.
모델 작업은 선생님이 쓰는 AI 에이전트가 맡고, 이 프로그램은 답을 검산해요.

## 사용자가 해설 제작·문제지 읽기·해설 수정을 맡길 때

`skills/forteachers/SKILL.md`를 읽고 그대로 따라요. 요약하면 `./ft next --wait 120`으로 단계 요청을 받고, JSON 답을 써서
출력의 `then_run`(`./ft answer …`)으로 보내는 일을 반복해요. 해설지를 새로 만들고, 읽고, 고치고, 내보내는 일은 `./ft new`·`open`·`save`·
`export` 같은 명령으로 해요(같은 문서의 "해설지를 대화로 다루기").

## 이 저장소의 코드를 고칠 때

- 구조: `docs/ARCHITECTURE.md`. 기여 방법: `CONTRIBUTING.md`.
- 검증은 `bash scripts/verify.sh` 하나로 해요. 마지막 줄이 `ALL CHECKS PASSED`여야 해요.
- `data/`, `server/data/`, `.env*`는 읽거나 커밋하지 않아요.
