@echo off
rem One-time setup: creates .venv and installs the requirements.
cd /d "%~dp0"
py -3 -m venv .venv || python -m venv .venv
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\python -m pip install -r requirements.txt
echo.
echo Done. Start Human Typer with "Human Typer.bat".
pause
