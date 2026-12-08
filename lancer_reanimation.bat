@echo off
setlocal EnableExtensions
title Reanimation polyvalente - Kairouan
cd /d "%~dp0"

rem ===========================================================================
rem  Ouvre le logiciel. C'est ce fichier que l'icone du Bureau appelle.
rem
rem  Aucun accent ici : la console Windows ne les affiche pas comme le
rem  Bloc-notes, et un message d'erreur illisible ne sert a personne.
rem ===========================================================================

if not exist ".venv\Scripts\python.exe" (
    echo ================================================
    echo   Le logiciel n'est pas encore installe sur ce poste.
    echo   Executer d'abord "installer.bat", une seule fois.
    echo ================================================
    echo.
    pause
    exit /b 1
)

set "VENV=%~dp0.venv\Scripts\python.exe"

rem Le dossier du programme sur le chemin d'import : sans lui, "import rea"
rem echoue quand ce fichier est lance depuis un dossier synchronise (OneDrive)
rem ou dont le nom porte un espace.
set "PYTHONPATH=%~dp0"
rem  HTTPS si un certificat est pose (C:\ReaService\https, INSTALLATION.md 2.8) :
rem  le navigateur s'ouvre alors en https.
set "SCHEMA=http"
for /f "usebackq delims=" %%s in (`"%VENV%" -c "import sys; sys.path.insert(0, r'%~dp0'); from rea.web import https; print('https' if https.actif() else 'http')" 2^>nul`) do set "SCHEMA=%%s"

rem L'adresse et le port viennent de rea\config.py, seul endroit ou ils sont
rem ecrits (SPEC 2.4, invariant 5). 127.0.0.1 : le logiciel n'est joignable que
rem depuis ce poste. Le jour du multi-postes, une seule ligne change, la-bas.
rem On insere le dossier explicitement dans sys.path : la sonde ne doit pas
rem dependre du repertoire courant, qui varie selon la facon dont l'icone
rem lance ce fichier.
set "REA_HOTE="
set "REA_PORT="
for /f "usebackq delims=" %%h in (`"%VENV%" -c "import sys; sys.path.insert(0, r'%~dp0'); import rea.config as c; print(c.HOTE)" 2^>nul`) do set "REA_HOTE=%%h"
for /f "usebackq delims=" %%p in (`"%VENV%" -c "import sys; sys.path.insert(0, r'%~dp0'); import rea.config as c; print(c.PORT)" 2^>nul`) do set "REA_PORT=%%p"

rem Si la sonde n'a rien rendu, on NE refuse PAS de demarrer : l'application
rem lit elle-meme sa configuration, et ces deux valeurs ne servent ici qu'a
rem ouvrir le navigateur. On retombe sur les valeurs par defaut du depot
rem (127.0.0.1:8501) plutot que d'afficher "installation incomplete" alors
rem que le logiciel demarre parfaitement (signale par le service le
rem 11 septembre : l'icone renvoyait cette erreur, il fallait lancer le
rem logiciel a la main).
if not defined REA_HOTE set "REA_HOTE=127.0.0.1"
if not defined REA_PORT set "REA_PORT=8501"

echo ================================================
echo   Demarrage du logiciel de reanimation...
echo.
echo   Le navigateur s'ouvre tout seul dans quelques
echo   secondes, sur %SCHEMA%://%REA_HOTE%:%REA_PORT%
echo.
echo   Accessible depuis ce poste uniquement.
echo.
echo   NE PAS FERMER CETTE FENETRE pendant l'utilisation :
echo   la fermer arrete le logiciel.
echo ================================================
echo.

rem Le navigateur s'ouvre depuis ici : le serveur, lui, n'ouvre rien, et
rem l'icone du Bureau n'ouvrirait sinon qu'une fenetre noire.
rem
rem L'attente guette le port plutot que de compter les secondes : sur un
rem poste lent, un delai fixe ouvre le navigateur sur une page d'erreur.
start "" /min powershell -NoProfile -ExecutionPolicy Bypass -Command "for ($i=0; $i -lt 120; $i++) { try { $c = New-Object Net.Sockets.TcpClient; $c.Connect('%REA_HOTE%', %REA_PORT%); $c.Close(); Start-Process '%SCHEMA%://%REA_HOTE%:%REA_PORT%'; break } catch { Start-Sleep -Milliseconds 500 } }"

rem REA_HOTE et REA_PORT sont lus par rea\config.py : le serveur ecoute la.
"%VENV%" -m rea.web

echo.
echo Le logiciel est arrete.
pause
endlocal
