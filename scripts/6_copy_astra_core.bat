@echo off
rem Copies the 11 ASTRA files that live mode needs from D:\ASTRA-repro into astra_core\ (no .env, no results)
cd /d %~dp0..
for %%f in (adastr astra_config datasets_astra model_clients prompt run_astra run_selector table2tree tree_quality_evaluator treeqa treeqa_original) do copy /Y "D:\ASTRA-repro\%%f.py" "astra_core\%%f.py"
echo.
echo Done. astra_core now has:
dir /b astra_core
pause
