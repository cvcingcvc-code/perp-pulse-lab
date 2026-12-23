@echo off
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONUTF8=1
where py >nul 2>&1
if errorlevel 1 (set "PY=python") else (set "PY=py -3")
%PY% pulse.py snapshot
if errorlevel 1 goto finish
%PY% pulse.py demo
:finish
pause
