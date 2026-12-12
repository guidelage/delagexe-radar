@echo off
cd /d "%~dp0.."
call ".venv\Scripts\activate.bat"
set PYTHONIOENCODING=utf-8
if not exist data mkdir data
echo ===== %date% %time% radar ===== >> data\radar.log
python -m src.main --mode radar --limit 3 >> data\radar.log 2>&1
