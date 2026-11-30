@echo off
REM Step 1: pack all results from D:\ASTRA-repro into data\astra.db (free, no API calls, ~2-5 min)
set PYTHONUTF8=1
cd /d "%~dp0.."
python tools\export_db.py --repro D:\ASTRA-repro
pause
