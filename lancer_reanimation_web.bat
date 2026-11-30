@echo off
setlocal EnableExtensions
title Reanimation polyvalente - Nouvelle interface (essai)
cd /d "%~dp0"

rem Nouvelle interface web (ARCHITECTURE.md), en essai a cote de l'actuelle.
rem Meme base, meme poste : port 8502, l'interface actuelle garde le 8501.

if not exist ".venv\Scripts\python.exe" (
    echo Logiciel non installe. Executer installer.bat d'abord.
    pause
    exit /b 1
)

set "VENV=%~dp0.venv\Scripts\python.exe"
set "PYTHONPATH=%~dp0"
set "REA_HOTE=127.0.0.1"
set "REA_PORT_WEB=8502"

echo ================================================
echo   Reanimation polyvalente - NOUVELLE INTERFACE
echo   http://127.0.0.1:8502
echo ================================================
echo.

start "" /min powershell -NoProfile -ExecutionPolicy Bypass -Command "for ($i=0; $i -lt 120; $i++) { try { $c = New-Object Net.Sockets.TcpClient; $c.Connect('127.0.0.1', 8502); $c.Close(); Start-Process 'http://127.0.0.1:8502'; break } catch { Start-Sleep -Milliseconds 500 } }"

"%VENV%" -m rea.web

endlocal
