@echo off
REM Tests the Claude Code provider (Triumvirate 1.2.2): one tiny call per Anthropic model through the
REM "claude" program signed in with your Claude plan. Changes nothing. Result is shown here and saved to
REM ..\Triumvirate_runs\claude_code_check.txt
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Please run setup_and_test.bat first. & pause & exit /b 1)
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
if not exist "..\Triumvirate_runs" mkdir "..\Triumvirate_runs"
set "LOG=..\Triumvirate_runs\claude_code_check.txt"
echo === Claude Code check %date% %time% === > "%LOG%"
where claude >> "%LOG%" 2>&1
.venv\Scripts\python.exe check_claude_code.py >> "%LOG%" 2>&1
echo exit code %errorlevel% >> "%LOG%"
echo === done %date% %time% === >> "%LOG%"
type "%LOG%"
if /i not "%~1"=="nopause" pause
