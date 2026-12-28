@echo off
rem Runs the app on Windows. Installs what it needs the first time.
cd /d "%~dp0"
if exist .venv\ready goto run
py -3 -c "import sys; sys.exit(not (3, 10) <= sys.version_info[:2] <= (3, 15))" 2>nul
if errorlevel 1 (
  echo Python 3.10 to 3.15 is needed. Install it from https://www.python.org/downloads/
  pause
  exit /b 1
)
echo First run: installing, please wait...
py -3 -m venv --clear .venv
if errorlevel 1 goto failed
.venv\Scripts\python -m pip install -r requirements.txt
if errorlevel 1 goto failed
type nul > .venv\ready
:run
start "" .venv\Scripts\pythonw.exe main.py
exit /b 0
:failed
echo Installation failed. Please send the text above.
pause
exit /b 1
