@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
if not exist ".venv\Scripts\python.exe" (
    echo O sistema ainda nao foi instalado.
    echo De dois cliques no "instalar.bat" primeiro.
    echo.
    pause
    exit /b 1
)
rem A copia de seguranca do sistema e feita no servidor, todo dia as 06:10. Neste computador este .bat so explica isso.
".venv\Scripts\python.exe" -W ignore fazer_backup.py
echo.
pause
