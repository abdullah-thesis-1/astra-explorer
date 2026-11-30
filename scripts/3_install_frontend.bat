@echo off
REM Once: download the website libraries (needs Node.js installed, ~1-2 min)
cd /d "%~dp0..\frontend"
call npm install
pause
