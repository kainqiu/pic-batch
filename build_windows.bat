@echo off
rem Builds dist\pic-batch\pic-batch.exe. Run run_windows.bat once first.
cd /d "%~dp0"
if not exist .venv\ready (
  echo Please run run_windows.bat once first.
  pause
  exit /b 1
)
.venv\Scripts\python -m pip install pyinstaller==6.22.3
if errorlevel 1 goto end
.venv\Scripts\python -m PyInstaller --noconfirm --clean pic-batch.spec
if errorlevel 1 goto end
echo Done. Copy the whole folder dist\pic-batch to use it on other computers.
:end
pause
