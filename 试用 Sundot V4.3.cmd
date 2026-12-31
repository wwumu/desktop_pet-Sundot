@echo off
cd /d "%~dp0"
if exist "dist_v4_3\Sundot\Sundot.exe" (
  start "" "%~dp0dist_v4_3\Sundot\Sundot.exe"
) else (
  echo V4.3 build not found. Run build.cmd first.
  pause
)
