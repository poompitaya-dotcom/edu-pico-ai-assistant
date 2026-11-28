@echo off
rem Start the chat page. Double-click for real hardware, or run:  run_chat.bat --sim
cd /d "%~dp0"
set PY=.venv\Scripts\python.exe
if not exist "%PY%" set PY=..\starter\.venv\Scripts\python.exe
"%PY%" main.py chat %*
if errorlevel 1 pause
