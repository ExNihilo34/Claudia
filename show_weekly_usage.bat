@echo off
REM Shows this week's spending per model against your weekly limits.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Please run setup_and_test.bat first. & pause & exit /b 1)
call .venv\Scripts\activate.bat
python -m triumvirate usage
pause
