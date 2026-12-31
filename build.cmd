@echo off
setlocal
cd /d "%~dp0"
set "PY=%SUNDOT_BUILD_PYTHON%"
if not defined PY set "PY=%CD%\.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo The project virtual environment is missing. See README.md for setup.
    exit /b 1
)
if exist "%CD%\dist_v4_4\Sundot\data\" (
    echo A portable save directory exists in dist_v4_4\Sundot. Back it up and move it before building.
    exit /b 1
)
set "PYINSTALLER_CONFIG_DIR=%CD%\build\pyinstaller-cache"
"%PY%" -B -c "import os, sys; base = os.path.join(sys.base_prefix, 'Library', 'bin'); os.environ['PATH'] = base + os.pathsep + os.environ['PATH'] if os.path.isdir(base) else os.environ['PATH']; import PyInstaller.__main__; PyInstaller.__main__.run()" --noconfirm --clean --windowed --onedir ^
    --name Sundot --distpath dist_v4_4 --workpath build/v4_4 --specpath build/v4_4 ^
    --add-data "%CD%\assets:assets" --icon "%CD%\assets\sundot.ico" "%CD%\main.py"
if errorlevel 1 exit /b %errorlevel%
copy /Y "%CD%\PORTABLE_README.txt" "%CD%\dist_v4_4\Sundot\README.txt" >nul
if errorlevel 1 exit /b %errorlevel%
if exist "%CD%\THIRD_PARTY_LICENSES" xcopy "%CD%\THIRD_PARTY_LICENSES\*" "%CD%\dist_v4_4\Sundot\THIRD_PARTY_LICENSES" /E /I /Y >nul
exit /b %errorlevel%
