@echo off
chcp 65001 >nul
title Dan Hub - Instalar agente
cd /d "%~dp0"

set "PYEXE="
py -3 --version >nul 2>&1 && set "PYEXE=py"
if not defined PYEXE for %%V in (313 312 311 310) do if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"
if not defined PYEXE (
  echo  Rode primeiro "Iniciar Dan Hub.bat" - ele instala o Python.
  pause
  exit /b 1
)

echo.
echo  O agente permite que o Dan Hub monitore e controle ESTE computador.
echo  O servidor Dan Hub precisa estar aberto.
echo.
set "HUB=https://127.0.0.1:8443"
set "IN="
set /p "IN=Endereco do Dan Hub [Enter = servidor neste PC]: "
if not "%IN%"=="" set "HUB=%IN%"

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install-agent-windows.ps1" -Hub "%HUB%" -Python "%PYEXE%"
pause
