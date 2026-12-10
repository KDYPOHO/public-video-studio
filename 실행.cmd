@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" (
  echo 이 폴더의 처음설치.cmd를 먼저 두 번 눌러 주세요.
  pause
  exit /b 1
)
if not exist "app\dist\index.html" (
  echo 화면 준비가 필요합니다. 처음설치.cmd를 다시 두 번 눌러 주세요.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -X utf8 -m studio
if errorlevel 1 pause
