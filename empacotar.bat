@echo off
rem Gera drop-deploy.zip com o projeto pronto para subir no PythonAnywhere.
rem Sai do ultimo commit: .env, banco, outbox, logs e .venv nunca entram.
cd /d "%~dp0"
git add -A
git commit -q -m "Atualiza projeto" 2>nul
git archive --format=zip -o drop-deploy.zip HEAD || goto :erro
echo.
echo drop-deploy.zip criado em %cd%
echo 1. PythonAnywhere ^> Files: envie o drop-deploy.zip para a sua pasta inicial
echo 2. PythonAnywhere ^> Consoles ^> Bash, cole:
echo    unzip -o ~/drop-deploy.zip -d ~/Trabalho-PWD ^&^& bash ~/Trabalho-PWD/deploy/pythonanywhere.sh
pause
goto :eof
:erro
echo Falhou ao gerar o zip.
pause
