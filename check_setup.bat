@echo off
REM Checks your keys and pings every configured model once (costs a few cents in total).
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Please run setup_and_test.bat first. & pause & exit /b 1)
call .venv\Scripts\activate.bat
python -m triumvirate doctor --ping
pause
