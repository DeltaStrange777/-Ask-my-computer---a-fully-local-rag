@echo off
REM Double-click to start the assistant. Edit the env name if yours differs.
cd /d "%~dp0"
call conda activate my_clone
set HF_HUB_OFFLINE=1
set ANONYMIZED_TELEMETRY=False
streamlit run assistant_app.py --browser.gatherUsageStats false
pause
