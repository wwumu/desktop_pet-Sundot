@echo off
cd /d "%~dp0"
if exist "dist_v3\Sundot\Sundot.exe" (
  start "" "%~dp0dist_v3\Sundot\Sundot.exe"
) else (
  echo V3 build not found. Run build.cmd first.
  pause
)
