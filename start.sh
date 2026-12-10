#!/usr/bin/env sh
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
export PYTHONUTF8=1
if [ ! -x .venv/bin/python ]; then
  printf '%s\n' '이 폴더의 처음설치.command를 먼저 여세요. 자세한 안내: docs/설치및사용.md' >&2
  exit 1
fi
if [ ! -f app/dist/index.html ]; then
  printf '%s\n' '화면 준비가 필요합니다. 처음설치.command를 다시 여세요.' >&2
  exit 1
fi
exec .venv/bin/python -X utf8 -m studio "$@"
