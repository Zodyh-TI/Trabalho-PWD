@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Criando ambiente virtual...
  python -m venv .venv || goto :erro
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :erro
)
".venv\Scripts\python.exe" rodar.py
goto :eof
:erro
echo.
echo Falhou. Confira se o Python 3.12+ esta instalado.
pause
