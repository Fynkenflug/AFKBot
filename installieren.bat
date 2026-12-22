@echo off
setlocal
cd /d "%~dp0"
set "PY="

echo Suche Python ...
>installieren.log echo Start %date% %time%
call :suche
if defined PY goto gefunden

echo Passendes Python fehlt. Lade Python 3.13 von python.org ...
set "SETUP=%TEMP%\python-3.13.15-amd64.exe"
"%SystemRoot%\System32\curl.exe" -fL --retry 3 -o "%SETUP%" https://www.python.org/ftp/python/3.13.15/python-3.13.15-amd64.exe
if errorlevel 1 (
  >>installieren.log echo FEHLER: Download
  goto keinpython
)
echo Pruefe die Signatur ...
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -Command "$s = Get-AuthenticodeSignature -LiteralPath $env:SETUP; if ($s.Status -ne 'Valid' -or $s.SignerCertificate.Subject -notlike '*Python Software Foundation*') { exit 1 }"
if errorlevel 1 (
  >>installieren.log echo FEHLER: Signatur
  echo Die Signatur passt nicht, breche zur Sicherheit ab.
  goto keinpython
)
echo Installiere Python 3.13 ...
start "" /wait "%SETUP%" /passive InstallAllUsers=0 PrependPath=0 Include_launcher=0 Include_test=0 Shortcuts=0
>>installieren.log echo Python-Setup beendet mit Code %errorlevel%
call :suche
if defined PY goto gefunden

:keinpython
>>installieren.log echo FEHLER: kein Python
echo.
echo Python konnte nicht gefunden oder installiert werden.
echo Bitte dieses Fenster offen lassen und die Meldungen oben pruefen.
pause
exit /b 1

:gefunden
echo Benutze "%PY%"
>>installieren.log echo Python: "%PY%"
"%PY%" -m venv --clear .venv || goto fehler
".venv\Scripts\python.exe" -m pip --log installieren.log install -r requirements.txt || goto fehler
if not exist eigene-config.toml copy eigene-config.beispiel.toml eigene-config.toml >nul
echo.
>>installieren.log echo FERTIG
echo Fertig. Als Naechstes testen.bat starten.
pause
exit /b 0

:fehler
>>installieren.log echo FEHLER: venv oder pip
echo.
echo Installation fehlgeschlagen. Die Meldung steht oben.
pause
exit /b 1

:suche
rem Nur 3.11 bis 3.14: fuer neuere Versionen fehlt onnxruntime.
rem Feste Installationsorte zuerst, die brauchen weder PATH noch App-Aliase.
for %%V in (3.13 3.14 3.12 3.11) do call :pruefe "%LocalAppData%\Python\pythoncore-%%V-64\python.exe"
for %%V in (313 314 312 311) do call :pruefe "%LocalAppData%\Programs\Python\Python%%V\python.exe"
for %%V in (313 314 312 311) do call :pruefe "%ProgramFiles%\Python%%V\python.exe"
if defined PY exit /b 0
for /f "delims=" %%P in ('py -3 -c "import sys; print(sys.executable)" 2^>nul') do call :pruefe "%%P"
for /f "delims=" %%P in ('python -c "import sys; print(sys.executable)" 2^>nul') do call :pruefe "%%P"
exit /b 0

:pruefe
if defined PY exit /b 0
if not exist "%~1" exit /b 0
"%~1" -c "import sys; sys.exit(not (3, 11) <= sys.version_info[:2] <= (3, 14))" >nul 2>nul && set "PY=%~1"
exit /b 0
