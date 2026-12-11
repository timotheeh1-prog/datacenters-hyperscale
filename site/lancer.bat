@echo off
rem Double-cliquez sur ce fichier pour lancer le site, puis ouvrez http://127.0.0.1:5000
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto lancement
if not exist "..\..\..\.build\dc_deps\flask\__init__.py" goto installer
if not exist "%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" goto installer
if defined ANTHROPIC_API_KEY goto installer
if defined ANTHROPIC_AUTH_TOKEN goto installer
if exist "cle_api.txt" goto installer
setlocal
set "PYTHONPATH=%~dp0..\..\..\.build\dc_deps"
start "" http://127.0.0.1:5000
"%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" -B app.py
pause
exit /b
:installer
if not exist ".venv\Scripts\python.exe" (
    echo Installation des dependances, une seule fois...
    python -m venv .venv
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)
:lancement
start "" http://127.0.0.1:5000
".venv\Scripts\python.exe" app.py
pause
