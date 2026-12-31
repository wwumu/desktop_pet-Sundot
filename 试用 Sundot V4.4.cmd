@echo off
setlocal
cd /d "%~dp0"
set "SUNDOT_EXE=%~dp0dist_v4_4\Sundot\Sundot.exe"
if not exist "%SUNDOT_EXE%" goto missing
if /i "%~1"=="--smoke-test" goto smoke
start "" "%SUNDOT_EXE%"
exit /b %errorlevel%

:smoke
start "" /wait "%SUNDOT_EXE%" --smoke-test
exit /b %errorlevel%

:missing
echo V4.4 build not found. Run build.cmd first.
if "%~1"=="" pause
exit /b 1
