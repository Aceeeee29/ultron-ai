@echo off
cd /d "%~dp0"
set "ULTRON_HOME=%~dp0"
if not exist "%ULTRON_HOME%.venv\Scripts\python.exe" call "%ULTRON_HOME%setup.bat"
if not exist "%ULTRON_HOME%.venv\Scripts\python.exe" exit /b 1
title ULTRON

rem After an update that adds libraries, install them once (requirements.txt changed since last time).
fc /b "%ULTRON_HOME%requirements.txt" "%ULTRON_HOME%.venv\requirements.stamp" >nul 2>nul
if errorlevel 1 (
  echo Updating ULTRON libraries...
  "%ULTRON_HOME%.venv\Scripts\python.exe" -m pip install --quiet -r "%ULTRON_HOME%requirements.txt"
  if not errorlevel 1 copy /y "%ULTRON_HOME%requirements.txt" "%ULTRON_HOME%.venv\requirements.stamp" >nul
)

rem Windows Terminal draws ULTRON best (colours + Braille face). Fall back to a normal console.
rem Absolute paths: wt does not resolve relative commands against the folder set by cd.
where wt >nul 2>nul
if %errorlevel%==0 (
  start "" wt -d "%ULTRON_HOME%." --title ULTRON "%ULTRON_HOME%.venv\Scripts\python.exe" "%ULTRON_HOME%main.py"
) else (
  "%ULTRON_HOME%.venv\Scripts\python.exe" "%ULTRON_HOME%main.py"
  if errorlevel 1 pause
)
