@echo off
REM Starts a Triumvirate planning conversation. Extra words are passed through,
REM e.g.  start_triumvirate.bat chat --attach "C:\AI Agent\notes.pdf"
REM       start_triumvirate.bat status
REM       start_triumvirate.bat resume <run id> --note "..."
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Please run setup_and_test.bat first. & pause & exit /b 1)
call .venv\Scripts\activate.bat
python -m triumvirate %*
pause
