@echo off
setlocal
cd /d "%~dp0backend"

if not exist ".venv\Scripts\python.exe" (
  py -3 -m venv .venv >nul 2>nul
  if not exist ".venv\Scripts\python.exe" python -m venv .venv >nul 2>nul
  if not exist ".venv\Scripts\python.exe" goto no_python
)

".venv\Scripts\python.exe" -c "import fastapi, pandas, sqlalchemy, openpyxl, multipart" >nul 2>nul
if errorlevel 1 (
  echo Installing JANSEVA AI dependencies...
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 goto install_error
)

echo Starting JANSEVA AI at http://127.0.0.1:8000
start "" http://127.0.0.1:8000
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
goto end

:no_python
echo Python 3.10 or newer was not found. Install Python from https://www.python.org/downloads/ with Add Python to PATH enabled, then run this file again.
pause
goto end

:install_error
echo Dependency installation failed. Check your internet connection and Python version, then rerun this file.
pause

:end
endlocal
