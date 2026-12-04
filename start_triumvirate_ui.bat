@echo off
REM Opens the Triumvirate web interface in your browser (version 1.2). Keep this window open while you
REM use it; close it (or press Ctrl+C) to stop. A build that is running keeps its saved progress.
REM Extra words go before "ui", e.g.  start_triumvirate_ui.bat --mock   (then EVERY session in that
REM window is a free simulation; the page cannot switch it off)
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Please run setup_and_test.bat first. & pause & exit /b 1)
call .venv\Scripts\activate.bat
python -m triumvirate %* ui
pause
