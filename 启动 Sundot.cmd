@echo off
cd /d "%~dp0"
if exist "dist_v4_2_2\Sundot\Sundot.exe" (
  start "" "%~dp0dist_v4_2_2\Sundot\Sundot.exe"
) else (
  call "%~dp0start.cmd"
)
