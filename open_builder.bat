@echo off
REM Opens the builder page of Claudia's window: plan a new agent with Claude, Gemini and ChatGPT,
REM see the cost estimate, then build. (Same as claudia_app.bat --page builder.)
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Please run setup_and_test.bat first. & pause & exit /b 1)
call .venv\Scripts\activate.bat
python -m triumvirate %* ui
if errorlevel 1 pause
