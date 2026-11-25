@echo off
cd /d "%~dp0"
set "AEGIS_HOME=%~dp0"
if not exist "%AEGIS_HOME%.venv\Scripts\python.exe" call "%AEGIS_HOME%setup.bat"
if not exist "%AEGIS_HOME%.venv\Scripts\python.exe" exit /b 1
title AEGIS

rem After an update that adds libraries, install them once (requirements.txt changed since last time).
fc /b "%AEGIS_HOME%requirements.txt" "%AEGIS_HOME%.venv\requirements.stamp" >nul 2>nul
if errorlevel 1 (
  echo Updating AEGIS libraries...
  "%AEGIS_HOME%.venv\Scripts\python.exe" -m pip install --quiet -r "%AEGIS_HOME%requirements.txt"
  if not errorlevel 1 copy /y "%AEGIS_HOME%requirements.txt" "%AEGIS_HOME%.venv\requirements.stamp" >nul
)

rem Windows Terminal draws AEGIS best (colours + Braille face). Fall back to a normal console.
rem Absolute paths: wt does not resolve relative commands against the folder set by cd.
where wt >nul 2>nul
if %errorlevel%==0 (
  start "" wt -d "%AEGIS_HOME%." --title AEGIS "%AEGIS_HOME%.venv\Scripts\python.exe" "%AEGIS_HOME%main.py"
) else (
  "%AEGIS_HOME%.venv\Scripts\python.exe" "%AEGIS_HOME%main.py"
  if errorlevel 1 pause
)
