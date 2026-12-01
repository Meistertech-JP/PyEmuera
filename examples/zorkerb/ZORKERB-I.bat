@echo off
setlocal
rem ZORKERB-I: double-click to play. Needs Python 3.10 or later.
cd /d "%~dp0"
python PyEmuera.pyz ZORKERB-I
set "engineExit=%errorlevel%"
if "%engineExit%"=="9009" echo Python was not found. Install Python 3.10 or later.
pause
exit /b %engineExit%
