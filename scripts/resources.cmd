@echo off
setlocal
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
  echo LexBrief venv not found: .venv\Scripts\python.exe
  exit /b 1
)
".venv\Scripts\python.exe" -X utf8 "scripts\resources.py" %*
set "RC=%ERRORLEVEL%"
endlocal & exit /b %RC%
