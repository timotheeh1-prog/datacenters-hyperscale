@echo off
rem Double-cliquez sur ce fichier pour lancer le site, puis ouvrez http://127.0.0.1:5000
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Installation des dependances, une seule fois...
    python -m venv .venv
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)
start "" http://127.0.0.1:5000
".venv\Scripts\python.exe" app.py
pause
