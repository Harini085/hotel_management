@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  python -u main.py %*
) else (
  py -3 -u main.py %*
)
pause
