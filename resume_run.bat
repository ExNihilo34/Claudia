@echo off
REM Continues a build after an escalation or interruption.
REM Usage: double-click, then type the run id (see the escalation screen or: python -m triumvirate status).
REM With arguments it passes them through, e.g.  resume_run.bat resume <run id> --cap 6
REM Simulated (mock) runs:                        resume_run.bat --mock resume <run id>
setlocal EnableDelayedExpansion
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Please run setup_and_test.bat first. & pause & exit /b 1)
call .venv\Scripts\activate.bat
if not "%~1"=="" goto passthrough
python -m triumvirate status
echo.
set "RUNID="
set "NOTE="
set "CAP="
set /p RUNID=Type the run id to resume and press Enter: 
if "!RUNID!"=="" (echo No run id typed. & pause & exit /b 1)
set /p NOTE=Guidance for the models (optional, press Enter to skip): 
set /p CAP=New run cap in USD if the build stopped at its cap (optional, press Enter to keep it): 
set "ARGS=resume !RUNID!"
if not "!NOTE!"=="" set "ARGS=!ARGS! --note "!NOTE!""
if not "!CAP!"=="" set "ARGS=!ARGS! --cap !CAP!"
python -m triumvirate !ARGS!
goto done
:passthrough
python -m triumvirate %*
:done
pause
