@echo off
setlocal
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
  echo LexBrief venv not found: .venv\Scripts\python.exe
  echo Create it with: python -m venv .venv ^&^& .venv\Scripts\python.exe -m pip install -r requirements.txt
  exit /b 1
)
".venv\Scripts\python.exe" -X utf8 "scripts\studio_acceptance.py" %*
set "RC=%ERRORLEVEL%"
endlocal & exit /b %RC%
