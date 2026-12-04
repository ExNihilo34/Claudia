@echo off
REM The pilot: the advisory council's recommended FIRST PAID BUILD.
REM It builds a tiny tier-1 rehearsal agent (benchmarks\pilot_tier1.json) with a run cap of $4
REM for this build only (rule: $3, or $4 when the high estimate is above $3; it is $3.07).
REM Your normal cap in config\triumvirate.toml is not changed. Expected cost about $1.70.
REM Run demo_offline.bat (free) and check_setup.bat (cents) first.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Please run setup_and_test.bat first. & pause & exit /b 1)
if not exist "%~dp0.env" echo Note: no .env file was found in this folder, so the builder has no keys yet.
call .venv\Scripts\activate.bat
python -m triumvirate build --spec benchmarks\pilot_tier1.json --cap 4
pause
