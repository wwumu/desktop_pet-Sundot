@echo off
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo The project virtual environment is missing. See README.md for setup.
    exit /b 1
)
for /f "delims=" %%P in ('.venv\Scripts\python.exe -c "import sys; print(sys.base_prefix)"') do set "PYBASE=%%P"
if exist "%PYBASE%\Library\bin" set "PATH=%PYBASE%\Library\bin;%PATH%"
set "PYINSTALLER_CONFIG_DIR=%CD%\build\pyinstaller-cache"
"%PY%" -m PyInstaller --noconfirm --clean --windowed --onedir ^
    --name Sundot --distpath dist_v4_2_2 --workpath build/v4_2_2 --specpath build/v4_2_2 ^
    --add-data "%CD%\assets:assets" --icon "%CD%\assets\sundot.ico" "%CD%\main.py"
if errorlevel 1 exit /b %errorlevel%
copy /Y "%CD%\PORTABLE_README.txt" "%CD%\dist_v4_2_2\Sundot\README.txt" >nul
if errorlevel 1 exit /b %errorlevel%
if exist "%CD%\THIRD_PARTY_LICENSES" xcopy "%CD%\THIRD_PARTY_LICENSES\*" "%CD%\dist_v4_2_2\Sundot\THIRD_PARTY_LICENSES" /E /I /Y >nul
exit /b %errorlevel%
