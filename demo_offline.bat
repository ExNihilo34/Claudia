@echo off
REM Try Triumvirate with simulated models: no API keys, no cost.
REM The simulation always plans and builds the same small WordCount demo agent, whatever you type:
REM it rehearses the screens and the Windows setup, not the real models.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Please run setup_and_test.bat first. & pause & exit /b 1)
call .venv\Scripts\activate.bat
python -m triumvirate --mock
pause
