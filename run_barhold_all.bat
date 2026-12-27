@echo off
cd /d "%~dp0"
echo STEP 0: folder is %cd%
if not exist data mkdir data
if not exist results mkdir results
if not exist XAUUSDM1.csv (
  echo PROBLEM: XAUUSDM1.csv is not in this folder. Copy it next to this file, then run again.
  pause
  exit /b 1
)
echo STEP 1: converting XAUUSDM1.csv ...
python convert_mt5_csv.py XAUUSDM1.csv data\XAUUSD_M1.csv
if errorlevel 1 (
  echo PROBLEM IN STEP 1 - screenshot this window and send it.
  pause
  exit /b 1
)
if not exist data\XAUUSD_M1.csv (
  echo PROBLEM: step 1 did not create data\XAUUSD_M1.csv - screenshot this window and send it.
  pause
  exit /b 1
)
echo STEP 2: running the test, this takes a few minutes ...
python -m scalp_lab.barhold_test --data data\XAUUSD_M1.csv > results\barhold_report.txt 2>&1
type results\barhold_report.txt
echo.
echo DONE - screenshot this whole window and send it.
pause
