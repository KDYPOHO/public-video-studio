@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
set PYTHON_MANAGER_AUTOMATIC_INSTALL=false
set PYLAUNCHER_ALLOW_INSTALL=
set PYLAUNCHER_ALWAYS_INSTALL=
echo 공공영상 제작소 0.1 - 처음 설치
echo Python 3.11~3.13을 확인합니다.
py -3.12 -c "import sys; sys.exit(not ((3,11) <= sys.version_info[:2] <= (3,13)))" >nul 2>&1
if not errorlevel 1 goto py312
py -3.13 -c "import sys; sys.exit(not ((3,11) <= sys.version_info[:2] <= (3,13)))" >nul 2>&1
if not errorlevel 1 goto py313
py -3.11 -c "import sys; sys.exit(not ((3,11) <= sys.version_info[:2] <= (3,13)))" >nul 2>&1
if not errorlevel 1 goto py311
python -c "import sys; sys.exit(not ((3,11) <= sys.version_info[:2] <= (3,13)))" >nul 2>&1
if not errorlevel 1 goto pythonpath
echo.
echo Python 3.12 설치가 필요합니다.
echo 공식 설치 페이지: https://www.python.org/downloads/windows/
echo Python 3.12의 Windows installer 64-bit를 선택하세요.
echo 설치 첫 화면의 Add Python to PATH를 체크하고 설치하세요.
echo 설치가 끝나면 이 창을 닫고 처음설치.cmd를 다시 두 번 누르세요.
set SETUP_EXIT=1
goto done
:py312
py -3.12 -X utf8 maintenance\setup_local.py %*
goto result
:py313
py -3.13 -X utf8 maintenance\setup_local.py %*
goto result
:py311
py -3.11 -X utf8 maintenance\setup_local.py %*
goto result
:pythonpath
python -X utf8 maintenance\setup_local.py %*
:result
set SETUP_EXIT=%errorlevel%
:done
if not defined STUDIO_SETUP_NO_PAUSE pause
exit /b %SETUP_EXIT%
