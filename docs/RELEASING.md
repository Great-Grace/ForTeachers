# 릴리스 절차

판 번호는 `vX.Y.Z`입니다. 아직 0.x라 기능이 늘면 Y를, 고치기만 했으면 Z를 올립니다. 아래는 관리자가
`main`에서 판 하나를 내는 순서입니다. 예시는 `0.3.0`입니다.

## 1. 판 번호와 변경 기록 고치기

`main`이 최신이고 `bash scripts/verify.sh`의 마지막 줄이 `ALL CHECKS PASSED`인지 먼저 확인합니다. 화면을 바꾼 판이면
`bash scripts/e2e.sh`도 돌립니다.

판 번호는 다섯 곳에 있습니다. 모두 같은 번호로 고칩니다.

| 파일 | 고칠 곳 |
|---|---|
| `package.json` | `"version"` |
| `server/pyproject.toml` | `[project]`의 `version` |
| `server/uv.lock` | `name = "forteachers-server"` 항목의 `version`(`cd server && uv lock`으로 고치고, 다른 줄이 바뀌지 않았는지 확인) |
| `CITATION.cff` | `version`, `date-released` |
| `SECURITY.md` | "지원하는 판" 표의 최신 릴리스 줄(Y가 바뀔 때) |

`CHANGELOG.md`의 `## 다음 판`을 `## vX.Y.Z (YYYY-MM-DD)`로 바꾸고, 그 아래에 판 전체를 한 줄로 요약합니다(앞 판들과
같은 모양). 판 번호 확인:

```bash
grep -n '"version"' package.json
grep -n '^version' server/pyproject.toml
(cd server && uv lock --check)
```

이 변경을 커밋하고(`Release v0.3.0`처럼) `main`에 올린 뒤, CI의 verify가 초록인지 확인합니다.

## 2. 태그 올리기

```bash
git tag -a v0.3.0 -m "v0.3.0"
git push origin v0.3.0
```

`v*` 태그가 올라가면 [`.github/workflows/image.yml`](../.github/workflows/image.yml)이 이미지(amd64·arm64)를
빌드해 `ghcr.io/great-grace/forteachers:v0.3.0`과 `:latest`로 게시합니다. 선생님의 `./ft up`·`./ft update`는
`latest`를 받습니다(`compose.yaml`의 `FORTEACHERS_VERSION`로 판을 고정할 수 있습니다). 빌드는 수십 분 걸립니다.

```bash
gh run list --workflow image.yml --limit 1     # 상태 확인
gh run watch <run-id>                          # 끝날 때까지 보기
```

실패하면 원인을 고친 커밋을 `main`에 올리고, 같은 판을 다시 내야 하면 태그를 지우고 새 커밋에 다시 붙입니다.
이미지가 이미 게시된 뒤라면 판 번호를 올려(`v0.3.1`) 새로 냅니다.

## 3. GitHub 릴리스 만들기

릴리스 본문은 `CHANGELOG.md`의 해당 판 절을 그대로 씁니다.

```bash
awk '/^## v0\.3\.0 /{on=1; next} /^## /{if(on) exit} on' CHANGELOG.md > /tmp/notes.md
gh release create v0.3.0 --title "v0.3.0" --notes-file /tmp/notes.md --verify-tag
```

본문 끝에 이미지 주소(`ghcr.io/great-grace/forteachers:v0.3.0`)와 업데이트 방법(`./ft update`)을 한 줄 더해도
됩니다.

## 4. 확인

- [릴리스 페이지](https://github.com/Great-Grace/ForTeachers/releases)에 새 판이 "Latest"로 보이는지
- [패키지 페이지](https://github.com/Great-Grace/ForTeachers/pkgs/container/forteachers)에 새 태그가 있는지
- 깨끗한 폴더에서 `./ft up`이 새 이미지를 받아 켜지는지, 상태 줄의 버전이 새 판인지
- 다음 작업을 위해 `CHANGELOG.md` 맨 위에 `## 다음 판`을 다시 엽니다(첫 항목을 쓸 때 열어도 됩니다).
