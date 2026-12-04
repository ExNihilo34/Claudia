@echo off
REM Drag an existing agent's folder onto this file to build an improved version of it.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Please run setup_and_test.bat first. & pause & exit /b 1)
if "%~1"=="" (echo Drag an agent folder onto this file, or run: upgrade_agent.bat "C:\AI Agent\YourAgent" & pause & exit /b 1)
call .venv\Scripts\activate.bat
python -m triumvirate upgrade "%~1"
pause
