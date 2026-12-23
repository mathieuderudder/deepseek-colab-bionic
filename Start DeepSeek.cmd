@echo off
title DeepSeek
cd /d "%~dp0"
set "V=%USERPROFILE%\.deepseek-colab\venv"
if exist "%V%\Scripts\colab.exe" goto start
echo First-time setup, this takes about a minute...
py -3 -c "import sys; sys.exit(sys.version_info < (3, 12))" 2>nul
if errorlevel 1 (
  echo Python 3.12 or newer is missing. Install it from https://www.python.org/downloads/ and start this again.
  pause
  exit /b 1
)
py -3 -m venv "%V%"
"%V%\Scripts\python" -m pip install -q --disable-pip-version-check google-colab-cli==0.8.1
if errorlevel 1 (
  echo The setup failed, see the message above.
  pause
  exit /b 1
)
:start
"%V%\Scripts\python" -X utf8 app\dashboard.py
pause
