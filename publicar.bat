@echo off
rem Envia o projeto para o GitHub (repositorio Trabalho-PWD). Na primeira vez o Git
rem abre o navegador para voce entrar na sua conta do GitHub.
cd /d "%~dp0"
set /p GHUSER=Seu usuario do GitHub:
git remote remove origin 2>nul
git remote add origin https://github.com/%GHUSER%/Trabalho-PWD.git
git push -u origin main
if errorlevel 1 (
  echo.
  echo Falhou. Se o repositorio ja tem commits no GitHub, rode:
  echo   git pull origin main --allow-unrelated-histories   e depois   git push -u origin main
  echo Se ele nao existe, crie em https://github.com/new com o nome Trabalho-PWD, vazio.
  pause
  exit /b 1
)
echo.
echo Enviado. Agora, no console Bash do PythonAnywhere, cole:
echo   bash ^<(curl -fsSL https://raw.githubusercontent.com/%GHUSER%/Trabalho-PWD/main/deploy/pythonanywhere.sh) %GHUSER%
pause
