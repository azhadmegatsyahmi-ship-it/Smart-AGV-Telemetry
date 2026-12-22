@echo off
rem Double-click to start everything. Same as: python run_all.py
cd /d "%~dp0"
python run_all.py %*
pause
