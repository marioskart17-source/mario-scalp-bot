@echo off
cd /d "%~dp0"
if not exist results mkdir results
if not exist XAUUSDM1.csv (echo Put XAUUSDM1.csv in this folder first. & pause & exit /b)
python convert_mt5_csv.py XAUUSDM1.csv data\XAUUSD_M1.csv
if errorlevel 1 (echo CONVERT FAILED - screenshot this window. & pause & exit /b)
python -m scalp_lab.barhold_test --data data\XAUUSD_M1.csv > results\barhold_report.txt
type results\barhold_report.txt
echo.
echo DONE - screenshot this whole window and send it.
pause
