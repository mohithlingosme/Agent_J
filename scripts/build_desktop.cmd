@echo off
setlocal
cd /d "%~dp0.."
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" (
  echo Windows .NET Framework compiler not found.
  exit /b 1
)
"%CSC%" /nologo /target:winexe /langversion:5 /platform:anycpu /optimize+ /reference:System.dll /reference:System.Core.dll /reference:System.Drawing.dll /reference:System.Windows.Forms.dll /out:"LexBrief.exe" "scripts\LexBriefDesktop.cs"
if errorlevel 1 exit /b 1
start "" /wait "LexBrief.exe" --diagnose
if errorlevel 1 (
  echo Launcher built, but the local Python environment or desktop helper is missing.
  exit /b 1
)
echo Built and validated: %CD%\LexBrief.exe
endlocal
