@echo off
REM Opens the builder page of Claudia's window (4.0.0: it used to open in your browser).
REM Extra words go before "ui", e.g.  start_triumvirate_ui.bat --mock   (then EVERY session in that
REM window is a free simulation; the page cannot switch it off)
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Please run setup_and_test.bat first. & pause & exit /b 1)
call .venv\Scripts\activate.bat
python -m triumvirate %* ui
if errorlevel 1 pause
