@echo off
REM Opens the builder's planning window in your browser: plan a new agent with Claude, Gemini and ChatGPT,
REM see the cost estimate, then build. Keep this window open while you use it. (Same as the Builder page's
REM "Open the builder" button in the Claudia app.)
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Please run setup_and_test.bat first. & pause & exit /b 1)
call .venv\Scripts\activate.bat
python -m triumvirate %* ui
pause
