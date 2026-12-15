@echo off
REM Starts the local dashboard and opens it in your browser. Runs the audit every 30 minutes.
cd /d "%~dp0"
python -m whipo_audit serve --open --auto 30
pause
