#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
unset PYTHONPATH
if [[ ! -x .venv/bin/python ]]; then
  python3 -m venv .venv
fi
if [[ ! -e .venv/.ready || requirements.lock -nt .venv/.ready ]]; then
  .venv/bin/python -m pip install -r requirements.lock
  touch .venv/.ready
fi
(
  cd frontend
  if [[ ! -f dist/index.html || -n "$(find src public index.html package*.json tsconfig.json vite.config.ts -newer dist/index.html -print -quit)" ]]; then
    npm_cmd=(npm)
    if ! command -v npm >/dev/null && [[ -f ../.tools/npm/bin/npm-cli.js ]]; then
      npm_cmd=(node ../.tools/npm/bin/npm-cli.js)
    fi
    if [[ ! -x node_modules/.bin/vite || package-lock.json -nt node_modules/.package-lock.json ]]; then
      "${npm_cmd[@]}" install --no-audit --no-fund
    fi
    "${npm_cmd[@]}" run build
  fi
)
exec .venv/bin/python -m backend "$@"
