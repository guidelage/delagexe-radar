@echo off
cd /d "%~dp0.."
call ".venv\Scripts\activate.bat"
set PYTHONIOENCODING=utf-8
if not exist data mkdir data
echo ===== %date% %time% sniper-t23 ===== >> data\radar.log
python -m src.main --mode sniper --tiers 2,3 --lookback 90 --curate --limit 2 >> data\radar.log 2>&1
