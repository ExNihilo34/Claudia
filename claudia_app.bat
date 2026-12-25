@echo off
REM Opens Claudia's window. Closing it does not stop Claudia: start_claudia.bat runs her, this only shows her.
REM Try it with a made-up fleet first:  claudia_app.bat --demo
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (echo Please run setup_and_test.bat first. & pause & exit /b 1)
.venv\Scripts\python.exe -c "import PySide6.QtWidgets" 2>nul || (echo The window needs one more package. Please run setup_and_test.bat once. & pause & exit /b 1)
start "" .venv\Scripts\pythonw.exe -m claudia app %*
