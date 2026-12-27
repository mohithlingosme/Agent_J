@echo off
setlocal EnableExtensions
cd /d "%~dp0.."

rem Applies the power settings LexBrief needs on the 8 GB target laptop.
rem Requires an Administrator prompt. Read-only verification is check_power.cmd.

net session >nul 2>&1
if errorlevel 1 (
  echo This script must run from an Administrator command prompt.
  echo Right-click Command Prompt, choose "Run as administrator", then run this file.
  exit /b 1
)

echo Applying LexBrief power settings to the current scheme...
echo If a high-performance scheme is available it is activated first.
powercfg /setactive SCHEME_HIGH >nul 2>&1
if errorlevel 1 (
  echo NOTE: no High performance scheme on this build; staying on the current scheme.
)

rem Settings are addressed by GUID: some aliases (notably SUB_USB) are rejected by
rem powercfg on some Windows builds, and USB selective suspend has no setting alias.
rem Sleep after, hibernate after, hybrid sleep, wake timers.
call :set 238c9fa8-0aad-41ed-83f4-97be242c8f20 29f6c1db-86c6-4292-9c28-d8b36df39334 0 0
call :set 238c9fa8-0aad-41ed-83f4-97be242c8f20 9d7815a6-7ee4-497e-8888-515a05f02364 0 0
call :set 238c9fa8-0aad-41ed-83f4-97be242c8f20 94d3a615-a899-4ac5-ae2b-e4d8f634367f 0 0
call :set 238c9fa8-0aad-41ed-83f4-97be242c8f20 bd3b718a-0680-4d9d-8ab2-e1d2b4ac806d 1 1
rem Lid close action, hard disk idle, USB selective suspend, PCIe ASPM.
call :set 4f971e89-eebd-4455-a8de-9e59040e7347 5ca83367-6e45-459f-a27b-476b1d01c936 0 0
call :set 0012ee47-9041-4b5d-9b77-535fba8b1442 6738e2c4-e8a5-4a42-b16a-e040e769756e 0 0
call :set 2a737441-1930-4402-8d77-b2bebba308a3 48e6b7a6-50f5-4782-a5d4-53bb8f07e226 0 0
call :set 501a4d13-42af-4429-9fd1-a8218c268e20 ee12f906-d277-404b-b6da-e5fa1a576df5 0 0

rem Values are written first, while every setting is still present. Then remove
rem the hibernate file so neither manual hibernation nor a leftover transition can
rem stop a run. "powercfg /hibernate on" restores it after the project is finished.
powercfg /hibernate off >nul 2>&1
if errorlevel 1 echo WARNING: could not disable the hibernate file.

powercfg /setactive SCHEME_CURRENT >nul

echo.
echo Applied. Keep the laptop on AC power, with the lid open or in a ventilated
echo position, for long inference runs. The hibernate file is disabled as well;
echo run "powercfg /hibernate on" to restore manual hibernation later.
echo Re-run this file after a Windows feature update, which can restore defaults.
echo.

if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -X utf8 "scripts\check_power.py"
) else (
  echo Create the venv, then run check_power.cmd to verify.
)
exit /b 0

:set
set "GROUP=%~1"
set "SETTING=%~2"
set "AC=%~3"
set "DC=%~4"
powercfg /setacvalueindex SCHEME_CURRENT %GROUP% %SETTING% %AC% >nul
if errorlevel 1 echo WARNING: AC %GROUP%/%SETTING% was rejected
powercfg /setdcvalueindex SCHEME_CURRENT %GROUP% %SETTING% %DC% >nul
if errorlevel 1 echo WARNING: DC %GROUP%/%SETTING% was rejected
exit /b 0
