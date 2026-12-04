@echo off
REM Installs Claude Code with Anthropic's official installer (https://claude.ai/install.ps1, no administrator
REM rights needed; installs to %USERPROFILE%\.local\bin\claude.exe), then starts the sign-in with your Claude plan.
REM Log: ..\Triumvirate_runs\claude_code_install.txt
cd /d "%~dp0"
if not exist "..\Triumvirate_runs" mkdir "..\Triumvirate_runs"
set "LOG=..\Triumvirate_runs\claude_code_install.txt"
set "CL=%USERPROFILE%\.local\bin\claude.exe"
echo === Claude Code install %date% %time% === > "%LOG%"
if exist "%CL%" (echo already installed: %CL% >> "%LOG%") else (
  echo Installing Claude Code from https://claude.ai/install.ps1 ...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://claude.ai/install.ps1 | iex" >> "%LOG%" 2>&1
)
if not exist "%CL%" (echo INSTALL FAILED - claude.exe not found >> "%LOG%" & goto show)
"%CL%" --version >> "%LOG%" 2>&1
set ANTHROPIC_API_KEY=
echo --- auth status --- >> "%LOG%"
"%CL%" auth status >> "%LOG%" 2>&1
if errorlevel 1 (
  echo --- starting sign-in: a browser page opens, choose your Claude account and click Authorize --- >> "%LOG%"
  echo A browser page will open: choose your Claude account and click Authorize.
  "%CL%" auth login --claudeai
  echo --- auth status after sign-in --- >> "%LOG%"
  "%CL%" auth status >> "%LOG%" 2>&1
)
:show
echo === done %date% %time% === >> "%LOG%"
type "%LOG%"
pause
