@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe python -m venv .venv
if not exist .venv\Scripts\python.exe (
  echo Python nahi mila. python.org se install karo aur "Add python.exe to PATH" tick karo.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m pip install -q -r requirements.txt
if errorlevel 1 (
  echo Install fail hua. Internet check karo.
  pause
  exit /b 1
)
.venv\Scripts\python.exe jarvis.py %*
pause
