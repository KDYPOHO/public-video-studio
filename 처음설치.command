#!/bin/sh
cd "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)" || exit 1
export PATH="/opt/homebrew/bin:/opt/homebrew/opt/python@3.12/bin:/usr/local/bin:$PATH"
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8
setup_python=""
for candidate in python3.12 python3.13 python3.11 python3; do
  if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; sys.exit(not ((3,11) <= sys.version_info[:2] <= (3,13)))' >/dev/null 2>&1; then
    setup_python="$candidate"
    break
  fi
done
if [ -z "$setup_python" ]; then
  printf '%s\n' 'Python 3.11~3.13이 필요합니다. Apple Silicon macOS 15 이상에서 사용하세요.'
  printf '%s\n' 'Homebrew가 없다면 https://brew.sh 의 설치 안내를 먼저 확인하세요.'
  printf '%s\n' '터미널에서 실행할 명령: brew install python@3.12 whisper-cpp'
  printf '%s\n' '설치 후 이 파일을 다시 두 번 누르세요. 보안 설정을 변경하지 않습니다.'
  setup_exit=1
else
  "$setup_python" -X utf8 maintenance/setup_local.py "$@"
  setup_exit=$?
fi
if [ -z "${STUDIO_SETUP_NO_PAUSE:-}" ]; then
  printf '\n%s' 'Enter를 누르면 설치 창의 작업을 끝냅니다. '
  read -r setup_answer
fi
exit "$setup_exit"
