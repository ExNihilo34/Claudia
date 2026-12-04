@echo off
REM Runs Claudia's self-check. Safe to run any time: it changes no settings and spends nothing
REM (the builder's check may create its empty working folders next to this one).
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Please run setup_and_test.bat first. & pause & exit /b 1)
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set "CLAUDIA_HOME=%CD%"
.venv\Scripts\python.exe -m claudia doctor
echo.
.venv\Scripts\python.exe -m triumvirate doctor
pause
