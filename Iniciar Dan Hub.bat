@echo off
chcp 65001 >nul
title Dan Hub - Servidor
cd /d "%~dp0server"

call :acha_python
if not defined PYEXE goto sem_python

if not exist ".venv\pronto.txt" (
  echo.
  echo  Preparando o Dan Hub - so na primeira vez, leva 1 a 2 minutos...
  echo.
  "%PYEXE%" %PYARGS% -m venv .venv || goto erro
  ".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto erro
  echo ok> ".venv\pronto.txt"
)

echo.
echo  Abrindo https://localhost:8443 no navegador em alguns segundos.
echo  O navegador vai avisar que o certificado e autoassinado:
echo  clique em Avancado e depois em Continuar. Isso e esperado na rede local.
echo  Se o Windows perguntar sobre o firewall, permita em REDES PRIVADAS.
echo  Mantenha esta janela aberta enquanto usar o Dan Hub.
echo.
start "" /b cmd /c "timeout /t 7 >nul & start https://localhost:8443"
".venv\Scripts\python.exe" -m danhub
echo.
echo  O servidor foi encerrado.
pause
exit /b

:acha_python
set "PYEXE="
set "PYARGS="
py -3 --version >nul 2>&1 && (set "PYEXE=py" & set "PYARGS=-3" & exit /b)
for %%V in (313 312 311 310) do (
  if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" (set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" & exit /b)
)
exit /b

:sem_python
echo.
echo  Python nao encontrado. Instalando o Python 3.12 - apenas uma vez...
echo.
winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
call :acha_python
if defined PYEXE (
  start "" "%~f0"
  exit /b
)
echo.
echo  Nao consegui instalar o Python automaticamente.
echo  Baixe em https://www.python.org/downloads/ e marque "Add python.exe to PATH".
echo  Depois clique de novo em "Iniciar Dan Hub".
pause
exit /b 1

:erro
echo.
echo  Ocorreu um erro na preparacao. Verifique sua internet e tente de novo.
rmdir /s /q .venv 2>nul
pause
exit /b 1
