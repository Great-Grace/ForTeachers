#!/usr/bin/env bash
# 녹화본 재실행 벤치 진입점. 유료 호출 없음. 비공개 녹화본이 없으면 아무것도 하지 않고 exit 0.
# 자세한 내용: experiments/live_eval/README.md "녹화본 재실행 벤치"
set -euo pipefail
cd "$(dirname "$0")/.."

BASELINE=${FT_BENCH_BASELINE:-references/qa/bench/baseline.json}
PY=server/.venv/bin/python
[ -x "$PY" ] || PY=python3

skip() {
  echo "bench: skipped (no private QA data)"
  exit 0
}

[ -f "$BASELINE" ] || skip

# 데이터 폴더 이름은 기준 파일의 최상위 `data` 키에서 온다(저장소에 하드코딩하지 않는다)
DATA=()
while IFS= read -r name; do
  [ -n "$name" ] && DATA+=("$name")
done < <("$PY" - "$BASELINE" <<'PY'
import json
import sys

try:
    with open(sys.argv[1], encoding="utf-8") as handle:
        doc = json.load(handle)
except (OSError, ValueError):
    raise SystemExit(0)  # 못 읽는 기준 파일: 데이터가 없는 것으로 본다
for name in doc.get("data") or []:
    if isinstance(name, str) and name:
        print(name)
PY
)
[ "${#DATA[@]}" -gt 0 ] || skip

ARGS=()
for name in "${DATA[@]}"; do
  [ -d "references/qa/$name" ] || skip
  ARGS+=(--data "references/qa/$name")
done

exec "$PY" experiments/live_eval/rerun_recorded.py "${ARGS[@]}" \
  --baseline "$BASELINE" --workers "${FT_BENCH_WORKERS:-8}" "$@"
