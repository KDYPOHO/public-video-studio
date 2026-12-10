@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" (
  echo 먼저 README.md의 설치 순서를 완료해 주세요.
  pause
  exit /b 1
)
if not exist "app\dist\index.html" (
  echo 화면 빌드가 필요합니다. app 폴더에서 npm ci 후 npm run build를 실행해 주세요.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -X utf8 -m studio
if errorlevel 1 pause
