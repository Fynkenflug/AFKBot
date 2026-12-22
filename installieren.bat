@echo off
cd /d "%~dp0"
py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))"
if errorlevel 1 (
  echo Bitte zuerst Python 3.11 oder neuer von python.org installieren.
  pause
  exit /b 1
)
py -3 -m venv .venv || goto fehler
.venv\Scripts\python -m pip install -r requirements.txt || goto fehler
if not exist eigene-config.toml copy eigene-config.beispiel.toml eigene-config.toml >nul
echo.
echo Fertig. Als Naechstes testen.bat starten.
pause
exit /b 0
:fehler
echo Installation fehlgeschlagen. Die Meldung steht oben.
pause
exit /b 1
