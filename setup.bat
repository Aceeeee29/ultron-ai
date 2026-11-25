@echo off
title AEGIS setup
cd /d "%~dp0"
echo.
echo  === AEGIS one-time setup ===
echo.

where py >nul 2>nul
if errorlevel 1 (
  echo Python is not installed. Get Python 3.11 or newer from https://www.python.org/downloads/
  echo and TICK "Add python.exe to PATH" in the installer, then run this again.
  pause & exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating private Python environment...
  py -3 -m venv .venv || (echo Could not create the environment. & pause & exit /b 1)
)

echo Installing AEGIS libraries (needs internet)...
".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt || (echo Install failed. & pause & exit /b 1)
copy /y requirements.txt ".venv\requirements.stamp" >nul

echo Fetching speech engines and voice models (needs internet, about 250 MB the first time)...
".venv\Scripts\python.exe" fetch_assets.py

where ollama >nul 2>nul
if errorlevel 1 (
  echo.
  echo Ollama is not installed. Get it from https://ollama.com/download , install it,
  echo then run this setup again so the AI model can be downloaded.
  pause & exit /b 1
)

echo Downloading the AI model (about 5 GB, only the first time)...
ollama pull qwen3.5:9b

echo.
echo  Done! Start AEGIS with AEGIS.bat
pause
