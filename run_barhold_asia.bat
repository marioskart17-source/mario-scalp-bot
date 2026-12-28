@echo off
cd /d "%~dp0"
if not exist results mkdir results
if not exist data\XAUUSD_M1.csv (
  echo PROBLEM: data\XAUUSD_M1.csv is missing. Run run_barhold_all.bat first.
  pause
  exit /b 1
)
echo Running the Asia-hours stress test, a few minutes ...
python -W ignore -m scalp_lab.barhold_test --asia --data data\XAUUSD_M1.csv > results\barhold_asia.txt 2>&1
type results\barhold_asia.txt
echo.
echo DONE - screenshot this whole window and send it.
pause
