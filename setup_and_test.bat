@echo off
REM ======================================================================
REM  Claudia 4.75.0 - set up and test.  Safe to run again.
REM  Creates a private Python environment (.venv) in this folder and runs
REM  every test offline. Nothing outside this folder is touched.
REM ======================================================================
cd /d "%~dp0"
where python >nul 2>nul || (echo Python was not found. Install Python 3.11 or newer from python.org and tick "Add python.exe to PATH". & pause & exit /b 1)
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" || (echo Claudia needs Python 3.11 or newer. & pause & exit /b 1)
if not exist .venv\Scripts\python.exe (
  echo Creating a private Python environment in .venv ...
  python -m venv .venv || (echo Could not create the environment. & pause & exit /b 1)
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip >nul
echo Installing packages ...
python -m pip install -r requirements.txt || (echo Package installation failed - check your internet connection. & pause & exit /b 1)
echo.
echo Running the tests: offline, no cost, no real actions, your keys hidden from them ...
setlocal
set DRY_RUN=1
set CLAUDIA_HOME=
set CLAUDIA_BUILDER_DIR=
for /f "tokens=1 delims==" %%k in ('set') do (echo %%k | findstr /i "KEY TOKEN SECRET PASSWORD CREDENTIAL WEBHOOK" >nul && set "%%k=")
set RESULT=0
echo --- Claudia's own tests ---
set TRIUMVIRATE_SANDBOX=1
set QT_QPA_PLATFORM=offscreen
python -m pytest tests\unit tests\acceptance tests\desktop evals\heldout --import-mode=importlib -p no:cacheprovider
if errorlevel 1 set RESULT=1
echo --- The builder's tests: these take one to three minutes ---
set TRIUMVIRATE_SANDBOX=
python -m pytest tests\builder --import-mode=importlib -p no:cacheprovider
if errorlevel 1 set RESULT=1
endlocal & set RESULT=%RESULT%
echo.
if "%RESULT%"=="0" (echo ALL TESTS PASSED on this PC. Next: copy .env.example to .env, fill it in, then run claudia_doctor.bat) else (echo SOME TESTS FAILED. Do not start Claudia yet. Show this window to your assistant.)
pause
