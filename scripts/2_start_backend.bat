@echo off
REM Step 2: start the API server. Then open http://localhost:8000/docs
set PYTHONUTF8=1
cd /d "%~dp0.."
python -m uvicorn backend.app.main:app --port 8000 --reload
