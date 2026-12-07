#!/usr/bin/env bash
# 단일 검증 진입점. 유료 API 테스트는 포함하지 않는다. 하나라도 실패하면 non-zero.
set -euo pipefail
cd "$(dirname "$0")/.."

BIN=./node_modules/.bin
PY=server/.venv/bin/python
[ -x "$PY" ] || PY=python3

step() { printf '\n==> %s\n' "$1"; }

step "1/7 ruff (server experiments agent)"
"$PY" -m ruff check server experiments agent
step "2/7 tsc"
"$BIN/tsc" -b --pretty false
step "3/7 biome lint"
"$BIN/biome" lint .
step "4/7 vitest"
"$BIN/vitest" run
step "5/7 vite build"
"$BIN/vite" build
step "6/7 server unittest"
"$PY" -m unittest discover -s server -t .
step "7/7 experiments unittest"
(cd engine && "../$PY" -m unittest discover -p "test_*.py")
(cd experiments/live_eval && "../../$PY" -m unittest discover -p "test_[cgr]*.py")
"$PY" -m unittest discover -s experiments/golden -t experiments/golden -p "test_*.py"
"$PY" -m unittest discover -s experiments/figure_boxes -t experiments/figure_boxes -p "test_*.py"

printf '\nALL CHECKS PASSED\n'
