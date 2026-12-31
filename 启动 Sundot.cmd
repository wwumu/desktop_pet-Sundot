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
call "%~dp0start.cmd" %*
exit /b %errorlevel%
