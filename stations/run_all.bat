@echo off
rem Start all 11 charging bays. Bays 02 to 11 wait for dock requests.
cd /d "%~dp0"
python run_all.py --bays %*
pause
