@echo off
cd /d "%~dp0"
python -W ignore -m scalp_lab.spread_report
pause
