# 보안 문제 알리기

보안 문제는 공개 이슈로 올리지 말고 GitHub 저장소의 **Security → Report a vulnerability**로 비공개로 알려 주세요.

알려 줄 때 적어 주면 좋은 것:

- 영향받는 판(`git rev-parse --short HEAD`의 커밋, 또는 `docker image ls ghcr.io/great-grace/forteachers`의 태그)과
  `./ft doctor` 출력
- 재현 방법과 영향(예: 다른 프로그램이 `127.0.0.1:8030`의 API를 쓸 수 있음, 내보낸 문서에서 경로가 샘)
- 문제지·해설지가 필요하면 직접 만든 문항으로 재현해 주세요. 남의 시험지나 학생 정보는 첨부하지 마세요.

## 범위

이 프로그램은 선생님 컴퓨터 한 대에서 돌고, 서버는 `127.0.0.1`에만 열립니다. 신뢰 경계는
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)에 적었습니다. 특히 다음은 보안 문제로 봅니다.

- 작업자 토큰(`data/agent-token`) 없이 에이전트 경로(`/api/agent/*`)를 쓸 수 있는 경우
- 올린 파일(PDF·HWP·DOCX·이미지)로 컨테이너 밖 파일을 읽거나 쓰는 경우
- 모델 답(JSON)으로 서버에서 코드가 실행되거나 데이터 폴더 밖에 파일이 생기는 경우
- `./ft`의 오류 출력이나 사용량 기록(`.forteachers/usage.jsonl`)에 작업자 토큰이 나오는 경우

선생님이 연결한 AI 서비스로 문항 글과 쪽 이미지가 가는 것은 설계상 동작입니다(README의 "알아 둘 것").

## 지원하는 판

보안 수정은 `main`에 넣고 다음 릴리스로 냅니다. 지난 릴리스를 따로 고치지는 않으니 `./ft update`로 최신 판을 써 주세요.
