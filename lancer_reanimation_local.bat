@echo off
setlocal EnableExtensions
title Reanimation polyvalente - Local
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Logiciel non installe. Executer installer.bat d'abord.
    pause
    exit /b 1
)

set "VENV=%~dp0.venv\Scripts\python.exe"
set "PYTHONPATH=%~dp0"
rem  HTTPS si un certificat est pose (C:\ReaService\https, INSTALLATION.md 2.8) :
rem  le navigateur s'ouvre alors en https.
set "SCHEMA=http"
for /f "usebackq delims=" %%s in (`"%VENV%" -c "import sys; sys.path.insert(0, r'%~dp0'); from rea.web import https; print('https' if https.actif() else 'http')" 2^>nul`) do set "SCHEMA=%%s"
set "REA_HOTE=127.0.0.1"
set "REA_PORT=8501"

echo ================================================
echo   Reanimation polyvalente - MODE LOCAL
echo   %SCHEMA%://127.0.0.1:8501
echo ================================================
echo.

start "" /min powershell -NoProfile -ExecutionPolicy Bypass -Command "for ($i=0; $i -lt 120; $i++) { try { $c = New-Object Net.Sockets.TcpClient; $c.Connect('127.0.0.1', 8501); $c.Close(); Start-Process '%SCHEMA%://127.0.0.1:8501'; break } catch { Start-Sleep -Milliseconds 500 } }"

"%VENV%" -m rea.web

endlocal
