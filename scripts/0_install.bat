@echo off
REM Install the two extra packages the website server needs (into the existing astra environment)
pip install -r "%~dp0..\backend\requirements.txt"
pause
