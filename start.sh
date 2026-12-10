#!/usr/bin/env sh
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
export PYTHONUTF8=1
if [ ! -x .venv/bin/python ]; then
  printf '%s\n' '먼저 README.md의 가상환경 설치를 완료하세요.' >&2
  exit 1
fi
if [ ! -f app/dist/index.html ]; then
  printf '%s\n' '화면 빌드가 필요합니다: cd app && npm ci && npm run build' >&2
  exit 1
fi
exec .venv/bin/python -X utf8 -m studio "$@"
