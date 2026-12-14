@echo off
cd /d "%~dp0"
echo Running the replay on your recorded gold ticks (no orders)...
if not exist results mkdir results
python -m scalp_lab.stack_replay --ticks data/ticks_XAUUSD.csv > results\replay_report.txt 2>&1
type results\replay_report.txt
echo.
echo Saved to results\replay_report.txt - send me a screenshot of this window.
pause
