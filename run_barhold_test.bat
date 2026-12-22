@echo off
cd /d "%~dp0"
python -m scalp_lab.barhold_test --data data\XAUUSD_M1.csv > results\barhold_report.txt
type results\barhold_report.txt
pause
