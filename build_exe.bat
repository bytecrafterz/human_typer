@echo off
rem Optional: builds dist\HumanTyper.exe, a single file that runs without Python.
cd /d "%~dp0"
.venv\Scripts\python -m pip install --upgrade pyinstaller
.venv\Scripts\pyinstaller --noconfirm --clean --onefile --windowed --name HumanTyper --collect-data customtkinter run.pyw
echo.
echo Built dist\HumanTyper.exe
pause
