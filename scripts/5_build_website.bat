@echo off
REM Build the final website; afterwards 2_start_backend.bat serves everything at http://localhost:8000
cd /d "%~dp0..\frontend"
call npm run build
pause
