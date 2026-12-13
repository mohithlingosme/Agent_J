@echo off
rem The hourly selector. One line of output per run is the normal case:
rem SELECTED, BUSY or IDLE. It reads the backlog, writes at most one jobs row
rem and never loads a model. Registered by scripts\install_work_selector_task.ps1.
setlocal
cd /d "%~dp0.."
".venv\Scripts\python.exe" -X utf8 "scripts\work.py" tick
set "RC=%ERRORLEVEL%"
endlocal & exit /b %RC%
