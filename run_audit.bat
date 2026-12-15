@echo off
REM Runs one audit now (the dashboard picks up the result automatically).
cd /d "%~dp0"
python -m whipo_audit run
pause
