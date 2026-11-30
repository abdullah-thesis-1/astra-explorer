@echo off
REM Development website at http://localhost:5173 (keep 2_start_backend.bat running in another window)
cd /d "%~dp0..\frontend"
call npm run dev
