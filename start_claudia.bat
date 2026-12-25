@echo off
REM ======================================================================
REM  Starts Claudia (her Discord bot and schedulers) from this folder.
REM  Settings (config\), keys (.env), state and logs all stay in this folder.
REM  First time: setup_and_test.bat, then copy .env.example to .env and
REM  fill it in, then claudia_doctor.bat. Close this window to stop her.
REM  No "pause" at the end: "python -m claudia install-startup" runs this
REM  file hidden at logon, and a hidden window must be able to close so
REM  Windows can restart her. On an error the message stays up 60 seconds.
REM ======================================================================
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Please run setup_and_test.bat first. & timeout /t 60 & exit /b 1)
if not exist .env (echo No .env file yet: copy .env.example to .env and fill it in first. & timeout /t 60 & exit /b 1)
if not exist logs mkdir logs
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set "CLAUDIA_HOME=%CD%"
REM  She ends with code 75 when she wants to be started again ("Restart Claudia"), and with 3 when she already runs.
set "CLAUDIA_LAUNCHER=2"
:again
echo Starting Claudia ... (close this window to stop her)
.venv\Scripts\python.exe -m claudia bot
set "RC=%ERRORLEVEL%"
if "%RC%"=="75" goto again
if "%RC%"=="3" (timeout /t 15 & exit /b 3)
if not "%RC%"=="0" (
    echo Claudia stopped with an error (code %RC%^). See logs\claudia.log for details.
    timeout /t 60
)
endlocal & exit /b %RC%
