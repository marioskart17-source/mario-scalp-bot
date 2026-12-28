@echo off
cd /d "%~dp0"
if not exist results mkdir results
if not exist data\XAUUSD_M1.csv (
  echo PROBLEM: data\XAUUSD_M1.csv is missing. Run run_barhold_all.bat first.
  pause
  exit /b 1
)
echo Running the busy-hours candle-hold test, a few minutes ...
python -W ignore -m scalp_lab.barhold_test --filters --data data\XAUUSD_M1.csv > results\barhold_filters.txt 2>&1
type results\barhold_filters.txt
echo.
echo DONE - screenshot this whole window and send it.
pause
