@echo off
setlocal
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
  echo LexBrief venv not found at .venv\Scripts\python.exe
  endlocal & exit /b 1
)
".venv\Scripts\python.exe" -X utf8 "scripts\studio_perf.py" %*
set RC=%ERRORLEVEL%
endlocal & exit /b %RC%
