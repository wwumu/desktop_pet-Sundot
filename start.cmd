@echo off
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
set "PYW=.venv\Scripts\pythonw.exe"
if not exist "%PY%" (
    echo The project virtual environment is missing. See README.md for setup.
    if "%~1"=="" pause
    exit /b 1
)
if "%~1"=="" if exist "%PYW%" (
    start "" "%PYW%" "%CD%\main.py"
    if errorlevel 1 exit /b 1
    exit /b 0
)
"%PY%" main.py %*
set "RESULT=%errorlevel%"
if not "%RESULT%"=="0" if "%~1"=="" pause
exit /b %RESULT%
