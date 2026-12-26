@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0app" || exit /b 1
set PYTHONUTF8=1
where py.exe >nul 2>nul
if not errorlevel 1 (
  py -3 -IB -X utf8 follow.py open %*
) else (
  python -IB -X utf8 follow.py open %*
)
set "deck_exit=%errorlevel%"
if not "%deck_exit%"=="0" (
  echo Check the message above. Python 3.9 or later is required.
  pause
)
exit /b %deck_exit%
